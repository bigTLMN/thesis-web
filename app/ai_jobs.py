from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app import ai as ai_mod
from app.ai import (
    MODE_INSTRUCTIONS,
    AiError,
    AiTimeoutError,
    ai_enabled,
    ai_model,
    build_prompt,
    sanitize_output,
)
from app.config import (
    AI_BUSY_WAIT_SEC,
    AI_MAX_CHARS,
    AI_MAX_CUSTOM_INSTRUCTION,
    AI_QUOTA_GLOBAL,
    AI_QUOTA_IP,
    AI_QUOTA_SESSION,
)
from app.db import connect, tx, utcnow
from app.engine.apply_ai import (
    apply_rewrites_to_docx,
    get_paragraph,
    list_paragraphs,
    paragraph_text_hash,
)
from app.engine.inspect import inspect_docx
from app.worker import (
    current_source_path,
    get_job,
    job_write_lock,
    load_profile_rules,
    orig_path,
    set_latest_fixed,
)

logger = logging.getLogger("thesis.ai")
TAIPEI = ZoneInfo("Asia/Taipei")
ALLOWED_MODES = set(MODE_INSTRUCTIONS)

_ai_lock = threading.Lock()
_quota_lock = threading.Lock()


def _int_env(name: str, default: int) -> int:
    try:
        return max(int(os.environ.get(name, str(default))), 0)
    except ValueError:
        return default


def quota_session() -> int:
    return _int_env("THESIS_AI_QUOTA_SESSION", AI_QUOTA_SESSION)


def quota_ip() -> int:
    return _int_env("THESIS_AI_QUOTA_IP", AI_QUOTA_IP)


def quota_global() -> int:
    return _int_env("THESIS_AI_QUOTA_GLOBAL", AI_QUOTA_GLOBAL)


def busy_wait_sec() -> float:
    try:
        return max(float(os.environ.get("THESIS_AI_BUSY_WAIT", str(AI_BUSY_WAIT_SEC))), 0.05)
    except ValueError:
        return float(AI_BUSY_WAIT_SEC)


def taipei_day() -> str:
    return datetime.now(TAIPEI).date().isoformat()


def ip_key(ip: str) -> str:
    return hashlib.sha256((ip or "unknown").encode("utf-8")).hexdigest()


def reset_ai_runtime() -> None:
    # Tests may call this between cases; lock itself does not need reset unless held.
    return None


def _usage_counts(session_id: str, ip_hash: str, day: str) -> tuple[int, int, int]:
    conn = connect()
    session_n = conn.execute(
        "SELECT COUNT(*) AS n FROM ai_usage WHERE day = ? AND session_id = ?",
        (day, session_id),
    ).fetchone()["n"]
    ip_n = conn.execute(
        "SELECT COUNT(*) AS n FROM ai_usage WHERE day = ? AND ip = ?",
        (day, ip_hash),
    ).fetchone()["n"]
    global_n = conn.execute(
        "SELECT COUNT(*) AS n FROM ai_usage WHERE day = ?",
        (day,),
    ).fetchone()["n"]
    return int(session_n), int(ip_n), int(global_n)


def ai_status(session_id: str, ip: str) -> dict[str, Any]:
    day = taipei_day()
    session_n, ip_n, global_n = _usage_counts(session_id, ip_key(ip), day)
    remaining_session = max(quota_session() - session_n, 0)
    remaining_ip = max(quota_ip() - ip_n, 0)
    remaining_global = max(quota_global() - global_n, 0)
    return {
        "enabled": ai_enabled(),
        "model": ai_model(),
        "daily_remaining_session": min(remaining_session, remaining_ip),
        "daily_remaining_global": remaining_global,
        "max_chars": AI_MAX_CHARS,
    }


def _log_event(mode: str, model: str, chars: int, latency_ms: int, status: int) -> None:
    logger.info(
        "ai_rewrite ts=%s mode=%s model=%s chars=%s latency_ms=%s status=%s",
        utcnow(),
        mode,
        model,
        chars,
        latency_ms,
        status,
    )


def _record_usage(
    *,
    session_id: str,
    ip_hash: str,
    mode: str,
    model: str,
    chars: int,
    latency_ms: int,
    status: str,
) -> None:
    with tx() as db:
        db.execute(
            """
            INSERT INTO ai_usage (day, session_id, ip, ts, mode, model, chars, latency_ms, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (taipei_day(), session_id, ip_hash, utcnow(), mode, model, chars, latency_ms, status),
        )


def _check_and_reserve_quota(session_id: str, ip_hash: str) -> None:
    day = taipei_day()
    with _quota_lock:
        session_n, ip_n, global_n = _usage_counts(session_id, ip_hash, day)
        if session_n >= quota_session() or ip_n >= quota_ip():
            raise HTTPException(status_code=429, detail="今日 AI 潤稿次數已達上限，請明日再試")
        if global_n >= quota_global():
            raise HTTPException(status_code=429, detail="今日全站 AI 潤稿次數已達上限，請明日再試")


def paragraphs_for_job(job: dict[str, Any]) -> dict[str, Any]:
    path, kind = current_source_path(job["id"], job["orig_name"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="找不到文件")
    items = list_paragraphs(path)
    return {"source_kind": kind, "paragraphs": items}


def rewrite_paragraph(
    *,
    job: dict[str, Any],
    session_id: str,
    ip: str,
    paragraph_index: int,
    mode: str,
    custom_instruction: str | None,
) -> dict[str, Any]:
    if not ai_enabled():
        raise HTTPException(status_code=503, detail="AI 學術潤稿目前暫停服務")
    if mode not in ALLOWED_MODES:
        raise HTTPException(status_code=400, detail="不支援的潤稿模式")
    custom = (custom_instruction or "").strip()
    if len(custom) > AI_MAX_CUSTOM_INSTRUCTION:
        raise HTTPException(status_code=400, detail="附加說明最多 300 字")
    path, kind = current_source_path(job["id"], job["orig_name"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="找不到文件")
    try:
        _paragraph, info, paragraphs = get_paragraph(path, paragraph_index)
    except IndexError as exc:
        raise HTTPException(status_code=400, detail="段落編號超出範圍") from exc
    if paragraph_index < 0 or paragraph_index >= len(paragraphs):
        raise HTTPException(status_code=400, detail="段落編號超出範圍")
    original = info["text"]
    if not original.strip():
        raise HTTPException(status_code=400, detail="空白段落無法潤稿")
    if len(original) > AI_MAX_CHARS:
        raise HTTPException(status_code=400, detail="段落超過 2000 字上限")

    ip_hash = ip_key(ip)
    acquired = _ai_lock.acquire(timeout=busy_wait_sec())
    if not acquired:
        raise HTTPException(status_code=429, detail="AI 潤稿忙碌中，請稍後再試")

    model = ai_model()
    started = time.monotonic()
    status_code = 200
    usage_status = "started"
    try:
        _check_and_reserve_quota(session_id, ip_hash)
        _record_usage(
            session_id=session_id,
            ip_hash=ip_hash,
            mode=mode,
            model=model,
            chars=len(original),
            latency_ms=0,
            status="started",
        )
        prompt = build_prompt(original, mode, custom or None)
        try:
            raw = ai_mod.run_ai(prompt, model)
            suggested = sanitize_output(raw, original)
            usage_status = "ok"
        except AiTimeoutError:
            status_code = 504
            usage_status = "timeout"
            raise HTTPException(status_code=504, detail="AI 潤稿逾時，請稍後再試")
        except AiError as exc:
            status_code = exc.status_code
            usage_status = "error"
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except HTTPException as exc:
            status_code = exc.status_code
            usage_status = "rejected"
            raise
        except Exception as exc:
            status_code = 502
            usage_status = "error"
            raise HTTPException(status_code=502, detail="AI 潤稿暫時無法完成，請稍後再試") from exc

        rewrite_id = str(uuid.uuid4())
        can_apply = bool(info["can_apply"])
        reason = info["apply_block_reason"]
        job_missing = False
        with tx() as db:
            inserted = db.execute(
                """
                INSERT INTO ai_rewrites (
                  rewrite_id, job_id, session_id, paragraph_index, mode, model,
                  source_kind, original_text, suggested_text, original_hash, can_apply, created_at
                )
                SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                WHERE EXISTS (SELECT 1 FROM jobs WHERE id = ?)
                """,
                (
                    rewrite_id,
                    job["id"],
                    session_id,
                    paragraph_index,
                    mode,
                    model,
                    kind,
                    original,
                    suggested,
                    paragraph_text_hash(original),
                    1 if can_apply else 0,
                    utcnow(),
                    job["id"],
                ),
            )
            stored = db.execute(
                "SELECT rewrite_id FROM ai_rewrites WHERE rewrite_id = ?",
                (rewrite_id,),
            ).fetchone()
            if stored is None:
                job_missing = True
        if job_missing:
            raise HTTPException(status_code=404, detail="找不到文件")
        latency_ms = int((time.monotonic() - started) * 1000)
        _log_event(mode, model, len(original), latency_ms, status_code)
        return {
            "rewrite_id": rewrite_id,
            "paragraph_index": paragraph_index,
            "mode": mode,
            "model": model,
            "original_text": original,
            "suggested_text": suggested,
            "can_apply": can_apply,
            "apply_block_reason": reason,
        }
    finally:
        latency_ms = int((time.monotonic() - started) * 1000)
        if usage_status not in {"ok", "rejected"}:
            _log_event(mode, model, len(original), latency_ms, status_code if status_code != 200 else 502)
        _ai_lock.release()


def _next_ai_artifact(job_id: str, orig_name: str) -> Path:
    stem = Path(orig_name).stem or "thesis"
    safe = "".join(ch for ch in stem if ch.isalnum() or ch in {"-", "_", " ", "．", "。"})[:60] or "thesis"
    n = 1
    while True:
        candidate = orig_path(job_id).parent / f"{safe}_ai_{n}.docx"
        if not candidate.exists():
            return candidate
        n += 1


def apply_ai_rewrites(
    *,
    job: dict[str, Any],
    session_id: str,
    rewrite_ids: list[str],
) -> dict[str, Any]:
    if not rewrite_ids:
        raise HTTPException(status_code=400, detail="請選擇要套用的潤稿結果")
    rows = []
    conn = connect()
    for rid in rewrite_ids:
        row = conn.execute("SELECT * FROM ai_rewrites WHERE rewrite_id = ?", (rid,)).fetchone()
        if row is None:
            raise HTTPException(status_code=400, detail="找不到潤稿結果")
        if row["job_id"] != job["id"]:
            raise HTTPException(status_code=403, detail="潤稿結果不屬於此文件")
        if row["session_id"] != session_id:
            raise HTTPException(status_code=403, detail="潤稿結果不屬於目前工作階段")
        rows.append(row)

    with job_write_lock(job["id"]):
        path, kind = current_source_path(job["id"], job["orig_name"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="找不到文件")

        replacements: list[tuple[int, str, str]] = []
        seen_index: set[int] = set()
        for row in rows:
            if row["source_kind"] != kind:
                raise HTTPException(status_code=409, detail="文件已更新，請重新執行 AI 潤稿後再套用")
            try:
                _p, info, _paras = get_paragraph(path, int(row["paragraph_index"]))
            except IndexError as exc:
                raise HTTPException(status_code=409, detail="文件已更新，請重新執行 AI 潤稿後再套用") from exc
            current = info["text"]
            if current != row["original_text"] or paragraph_text_hash(current) != row["original_hash"]:
                raise HTTPException(status_code=409, detail="文件已更新，請重新執行 AI 潤稿後再套用")
            if not row["can_apply"] or not info["can_apply"]:
                raise HTTPException(
                    status_code=400,
                    detail=info["apply_block_reason"] or "此段落無法安全寫回",
                )
            idx = int(row["paragraph_index"])
            if idx in seen_index:
                raise HTTPException(status_code=400, detail="同一段落不可同時套用多筆潤稿")
            seen_index.add(idx)
            replacements.append((idx, row["original_text"], row["suggested_text"]))

        dest = _next_ai_artifact(job["id"], job["orig_name"])
        try:
            apply_rewrites_to_docx(path, dest, replacements)
        except RuntimeError as exc:
            if dest.exists():
                dest.unlink()
            message = str(exc)
            if "寫回後" in message:
                raise HTTPException(status_code=400, detail=message) from exc
            raise HTTPException(status_code=409, detail="文件已更新，請重新執行 AI 潤稿後再套用") from exc
        except ValueError as exc:
            if dest.exists():
                dest.unlink()
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception:
            if dest.exists():
                dest.unlink()
            raise

        # Original bytes must stay unchanged.
        orig_bytes = orig_path(job["id"]).read_bytes()
        job_row = get_job(job["id"])
        if job_row is None:
            raise HTTPException(status_code=404, detail="找不到文件")
        digest = hashlib.sha256(orig_bytes).hexdigest()
        stored = connect().execute("SELECT sha256 FROM jobs WHERE id = ?", (job["id"],)).fetchone()
        if stored and stored["sha256"] != digest:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail="原檔雜湊改變，已中止")

        set_latest_fixed(job["id"], dest.name)
    try:
        rules = load_profile_rules(job["profile_id"])
        report = inspect_docx(dest, rules, phase="reinspect")
        from app.worker import _save_findings

        _save_findings(job["id"], report, "reinspect")
    except Exception:
        logger.info(
            "ai_apply ts=%s mode=%s model=%s chars=%s latency_ms=%s status=%s",
            utcnow(),
            "apply",
            "-",
            len(replacements),
            0,
            200,
        )
    with tx() as db:
        db.execute("UPDATE jobs SET status = ? WHERE id = ?", ("fixed", job["id"]))

    logger.info(
        "ai_apply ts=%s mode=%s model=%s chars=%s latency_ms=%s status=%s",
        utcnow(),
        "apply",
        "-",
        sum(len(item[2]) for item in replacements),
        0,
        200,
    )
    return {
        "ok": True,
        "applied": len(replacements),
        "download_url": f"/api/jobs/{job['id']}/download/fixed",
        "filename": dest.name,
    }


def delete_rewrites_for_job(job_id: str) -> None:
    with tx() as db:
        db.execute("DELETE FROM ai_rewrites WHERE job_id = ?", (job_id,))
