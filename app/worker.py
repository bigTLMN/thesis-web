from __future__ import annotations

import hashlib
import json
import queue
import shutil
import threading
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config import FILE_TTL_DAYS, UPLOAD_DIR
from app.db import connect, dumps, loads, row_to_dict, tx, utcnow
from app.limits import commit_upload_bytes
from app.engine.fix import fix_docx
from app.engine.finding_copy import decorate_finding
from app.engine.inspect import _manual_guide_for, compute_health_score, inspect_docx
from app.engine.profile import is_builtin_profile, load_builtin, merge_rules, get_profile
from app.engine.safety import DocxSafetyError, validate_upload

_jobs: queue.Queue[tuple[str, str, dict[str, Any]]] = queue.Queue()
_started = False
_lock = threading.Lock()
_job_write_locks: dict[str, threading.Lock] = {}
_job_write_locks_guard = threading.Lock()


def job_write_lock(job_id: str) -> threading.Lock:
    with _job_write_locks_guard:
        lock = _job_write_locks.get(job_id)
        if lock is None:
            lock = threading.Lock()
            _job_write_locks[job_id] = lock
        return lock


def job_dir(job_id: str) -> Path:
    if not job_id or any(c not in "0123456789abcdef" for c in job_id) or len(job_id) != 32:
        raise ValueError("非法工作編號")
    path = (UPLOAD_DIR / job_id).resolve()
    if UPLOAD_DIR.resolve() not in path.parents and path != UPLOAD_DIR.resolve():
        raise ValueError("路徑越界")
    return path


def orig_path(job_id: str) -> Path:
    return job_dir(job_id) / "orig.docx"


def _safe_stem(orig_name: str) -> str:
    stem = Path(orig_name).stem or "thesis"
    return "".join(ch for ch in stem if ch.isalnum() or ch in {"-", "_", " ", "．", "。"})[:60] or "thesis"


def fixed_path(job_id: str, orig_name: str) -> Path:
    return job_dir(job_id) / f"{_safe_stem(orig_name)}_fixed.docx"


def latest_pointer_path(job_id: str) -> Path:
    return job_dir(job_id) / "latest_fixed.txt"


def set_latest_fixed(job_id: str, filename: str) -> None:
    name = Path(filename).name
    if not name.endswith(".docx") or name == "orig.docx":
        raise ValueError("非法修復檔名")
    pointer = latest_pointer_path(job_id)
    pointer.write_text(name, encoding="utf-8")
    pointer.chmod(0o600)


def latest_fixed_path(job_id: str, orig_name: str) -> Path:
    pointer = latest_pointer_path(job_id)
    if pointer.exists():
        name = pointer.read_text(encoding="utf-8").strip()
        if name and "/" not in name and "\\" not in name and ".." not in name:
            candidate = job_dir(job_id) / name
            if candidate.exists():
                return candidate
    return fixed_path(job_id, orig_name)


def source_kind_for(job_id: str, orig_name: str) -> str:
    latest = latest_fixed_path(job_id, orig_name)
    return "fixed" if latest.exists() else "orig"


def current_source_path(job_id: str, orig_name: str) -> tuple[Path, str]:
    kind = source_kind_for(job_id, orig_name)
    if kind == "fixed":
        return latest_fixed_path(job_id, orig_name), kind
    return orig_path(job_id), kind


def report_path(job_id: str, phase: str) -> Path:
    return job_dir(job_id) / f"report-{phase}.json"


def start_worker() -> None:
    global _started
    with _lock:
        if _started:
            return
        t = threading.Thread(target=_loop, name="thesis-worker", daemon=True)
        t.start()
        _started = True


def enqueue(job_id: str, action: str, payload: dict[str, Any] | None = None) -> None:
    start_worker()
    _jobs.put((job_id, action, payload or {}))


def _loop() -> None:
    while True:
        job_id, action, payload = _jobs.get()
        try:
            if action == "inspect":
                _run_inspect(job_id)
            elif action == "fix":
                _run_fix(job_id, payload.get("finding_ids"), bool(payload.get("from_fixed")))
        except Exception as exc:
            with tx() as db:
                db.execute(
                    "UPDATE jobs SET status = ?, error = ? WHERE id = ?",
                    ("error", str(exc)[:400], job_id),
                )
            traceback.print_exc()
        finally:
            _jobs.task_done()


def load_profile_rules(profile_id: str, session_id: str | None = None) -> dict[str, Any]:
    if is_builtin_profile(profile_id):
        return get_profile(profile_id)
    builtin = load_builtin()
    row = connect().execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    if not row:
        raise ValueError("找不到規則 profile")
    if session_id is not None and row["owner_id"] not in {None, session_id}:
        raise ValueError("無權使用此 profile")
    overlay = json.loads(row["rules_json"])
    merged = merge_rules(builtin, overlay)
    merged["id"] = row["id"]
    merged["name"] = row["name"]
    return merged


def create_job(session_id: str, filename: str, data: bytes, profile_id: str) -> dict[str, Any]:
    display = validate_upload(data, filename)
    load_profile_rules(profile_id, session_id)
    job_id = uuid.uuid4().hex
    dest_dir = job_dir(job_id)
    dest_dir.mkdir(parents=True, exist_ok=False)
    dest_dir.chmod(0o700)
    path = orig_path(job_id)
    if path.exists():
        raise RuntimeError("工作目錄已存在")
    commit_upload_bytes(path, data)
    path.chmod(0o600)
    sha = hashlib.sha256(data).hexdigest()
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(days=FILE_TTL_DAYS)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute(
            """
            INSERT INTO jobs (id, session_id, status, profile_id, orig_name, sha256, created_at, expires_at)
            VALUES (?, ?, 'queued', ?, ?, ?, ?, ?)
            """,
            (job_id, session_id, profile_id, display, sha, utcnow(), expires),
        )
    enqueue(job_id, "inspect")
    job = get_job(job_id)
    assert job is not None
    return job


def _raw_finding_id(job_id: str, finding_id: str) -> str:
    for phase in ("reinspect", "inspect"):
        prefix = f"{job_id}-{phase}-"
        if finding_id.startswith(prefix):
            return finding_id[len(prefix) :]
    public_prefix = f"{job_id}-"
    if finding_id.startswith(public_prefix):
        return finding_id[len(public_prefix) :]
    return finding_id


def _public_finding_id(job_id: str, finding_id: str) -> str:
    return f"{job_id}-{_raw_finding_id(job_id, finding_id)}"


def _job_has_working_docx(job_id: str, orig_name: str) -> bool:
    try:
        return latest_fixed_path(job_id, orig_name).exists()
    except ValueError:
        return False


def _current_findings_phase(job_id: str, from_fixed: bool | None = None) -> str:
    if from_fixed is True:
        return "reinspect"
    if from_fixed is False:
        return "inspect"
    row = connect().execute("SELECT status, orig_name FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row and (row["status"] == "fixed" or _job_has_working_docx(job_id, row["orig_name"])):
        return "reinspect"
    return "inspect"


def _save_findings(job_id: str, report: dict[str, Any], phase: str) -> None:
    with tx() as db:
        db.execute("DELETE FROM findings WHERE job_id = ? AND phase = ?", (job_id, phase))
        for f in report["findings"]:
            db.execute(
                """
                INSERT INTO findings (id, job_id, severity, category, location_json, message,
                  current_value, expected_value, autofixable, phase)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{job_id}-{phase}-{f['id']}",
                    job_id,
                    f["severity"],
                    f["category"],
                    dumps(f["location"]),
                    f["message"],
                    f.get("current"),
                    f.get("expected"),
                    1 if f.get("autofixable") else 0,
                    phase,
                ),
            )
        db.execute(
            "UPDATE jobs SET preview_json = ?, outline_json = ? WHERE id = ?",
            (dumps(report.get("preview") or []), dumps(report.get("outline") or []), job_id),
        )
    report_path(job_id, phase).write_text(dumps(report), encoding="utf-8")


def _run_inspect(job_id: str) -> None:
    row = connect().execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        return
    with tx() as db:
        db.execute("UPDATE jobs SET status = ?, error = NULL WHERE id = ?", ("inspecting", job_id))
    rules = load_profile_rules(row["profile_id"])
    source, kind = current_source_path(job_id, row["orig_name"])
    phase = "reinspect" if kind == "fixed" else "inspect"
    report = inspect_docx(source, rules, phase=phase)
    _save_findings(job_id, report, phase)
    done_status = "fixed" if kind == "fixed" else "ready"
    with tx() as db:
        db.execute("UPDATE jobs SET status = ? WHERE id = ?", (done_status, job_id))


def resolve_fix_selection(
    job_id: str,
    finding_ids: list[str] | None,
    from_fixed: bool | None = None,
) -> list[str]:
    if not finding_ids:
        raise ValueError("沒有勾選任何修復項目")
    phase = _current_findings_phase(job_id, from_fixed)
    stored = connect().execute(
        "SELECT id FROM findings WHERE job_id = ? AND phase = ?",
        (job_id, phase),
    ).fetchall()
    current_raw = {_raw_finding_id(job_id, r["id"]) for r in stored}
    other_phase = "inspect" if phase == "reinspect" else "reinspect"
    other_rows = connect().execute(
        "SELECT id FROM findings WHERE job_id = ? AND phase = ?",
        (job_id, other_phase),
    ).fetchall()
    other_raw = {_raw_finding_id(job_id, r["id"]) for r in other_rows}
    selected: list[str] = []
    seen: set[str] = set()
    expired = False
    for fid in finding_ids:
        raw = _raw_finding_id(job_id, fid)
        phase_tagged = fid.startswith(f"{job_id}-inspect-") or fid.startswith(f"{job_id}-reinspect-")
        tagged_phase = None
        if fid.startswith(f"{job_id}-reinspect-"):
            tagged_phase = "reinspect"
        elif fid.startswith(f"{job_id}-inspect-"):
            tagged_phase = "inspect"
        if tagged_phase and tagged_phase != phase:
            expired = True
            continue
        if raw in current_raw:
            if raw not in seen:
                selected.append(raw)
                seen.add(raw)
            continue
        if raw in other_raw or phase_tagged:
            expired = True
    if expired and not selected:
        raise ValueError("勾選的項目已過期，請重新整理健檢結果後再修復")
    if expired:
        raise ValueError("勾選的項目已過期，請重新整理健檢結果後再修復")
    if not selected:
        raise ValueError("勾選的項目無法對應目前健檢結果")
    return selected


def _run_fix(job_id: str, finding_ids: list[str] | None, from_fixed: bool = False) -> None:
    row = connect().execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        return
    with tx() as db:
        db.execute("UPDATE jobs SET status = ?, error = NULL WHERE id = ?", ("fixing", job_id))
    rules = load_profile_rules(row["profile_id"])
    with job_write_lock(job_id):
        dest = fixed_path(job_id, row["orig_name"])
        latest = latest_fixed_path(job_id, row["orig_name"])
        src = latest if from_fixed and latest.exists() else orig_path(job_id)
        phase = "reinspect" if src == dest else "inspect"
        inspect_report = inspect_docx(src, rules, phase=phase)
        selected = resolve_fix_selection(job_id, finding_ids, from_fixed=from_fixed)
        raw_ids = {f["id"] for f in inspect_report["findings"]}
        selected = [fid for fid in selected if fid in raw_ids]
        if not selected:
            raise ValueError("勾選的項目已過期，請重新整理健檢結果後再修復")
        work_src = src
        tmp_src = None
        if src.resolve() == dest.resolve():
            tmp_src = dest.with_name(dest.name + ".src.docx")
            shutil.copy2(src, tmp_src)
            work_src = tmp_src
        try:
            fix_docx(work_src, dest, rules, inspect_report["findings"], selected)
        finally:
            if tmp_src is not None and tmp_src.exists():
                tmp_src.unlink()
        dest.chmod(0o600)
        set_latest_fixed(job_id, dest.name)
        # verify original untouched
        sha = hashlib.sha256(orig_path(job_id).read_bytes()).hexdigest()
        if sha != row["sha256"]:
            raise RuntimeError("原檔雜湊改變，已中止")
        after_report = inspect_docx(dest, rules, phase="reinspect")
        before_health = inspect_report.get("health_score") or compute_health_score(inspect_report.get("findings") or [])
        after_health = after_report.get("health_score") or compute_health_score(after_report.get("findings") or [])
        before_score = int(before_health.get("score") or 0)
        after_score = int(after_health.get("score") or 0)
        after_findings = after_report.get("findings") or []
        before_ids = {f.get("id") for f in (inspect_report.get("findings") or [])}
        after_ids = {f.get("id") for f in after_findings}
        remaining_manual_count = sum(1 for f in after_findings if not f.get("autofixable"))
        after_report["fix_summary"] = {
            "before_score": before_score,
            "after_score": after_score,
            "score_delta": after_score - before_score,
            "applied_count": len(selected),
            "fixed_count": len(before_ids - after_ids),
            "remaining_count": len(after_findings),
            "remaining_manual_count": remaining_manual_count,
            "after_health_score": after_health,
        }
        _save_findings(job_id, after_report, "reinspect")
        with tx() as db:
            db.execute("UPDATE jobs SET status = ? WHERE id = ?", ("fixed", job_id))


def ensure_identity_fixed(job_id: str) -> dict[str, Any] | None:
    row = connect().execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        return None
    dest = fixed_path(job_id, row["orig_name"])
    latest = latest_fixed_path(job_id, row["orig_name"])
    if latest.exists():
        return get_job(job_id)
    rules = load_profile_rules(row["profile_id"])
    src = orig_path(job_id)
    with job_write_lock(job_id):
        latest = latest_fixed_path(job_id, row["orig_name"])
        if latest.exists():
            return get_job(job_id)
        shutil.copy2(src, dest)
        dest.chmod(0o600)
        set_latest_fixed(job_id, dest.name)
        sha = hashlib.sha256(orig_path(job_id).read_bytes()).hexdigest()
        if sha != row["sha256"]:
            raise RuntimeError("原檔雜湊改變，已中止")
        inspect_report = inspect_docx(src, rules, phase="inspect")
        after_report = inspect_docx(dest, rules, phase="reinspect")
        before_health = inspect_report.get("health_score") or compute_health_score(
            inspect_report.get("findings") or []
        )
        after_health = after_report.get("health_score") or compute_health_score(
            after_report.get("findings") or []
        )
        before_score = int(before_health.get("score") or 0)
        after_score = int(after_health.get("score") or 0)
        after_findings = after_report.get("findings") or []
        remaining_manual_count = sum(1 for f in after_findings if not f.get("autofixable"))
        after_report["fix_summary"] = {
            "before_score": before_score,
            "after_score": after_score,
            "score_delta": after_score - before_score,
            "applied_count": 0,
            "fixed_count": 0,
            "remaining_count": len(after_findings),
            "remaining_manual_count": remaining_manual_count,
            "after_health_score": after_health,
        }
        _save_findings(job_id, after_report, "reinspect")
        with tx() as db:
            db.execute("UPDATE jobs SET status = ? WHERE id = ?", ("fixed", job_id))
    return get_job(job_id)


def get_job(job_id: str, session_id: str | None = None) -> dict[str, Any] | None:
    if session_id is None:
        row = connect().execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    else:
        row = connect().execute(
            "SELECT * FROM jobs WHERE id = ? AND session_id = ?",
            (job_id, session_id),
        ).fetchone()
    job = row_to_dict(row)
    if not job:
        return None
    phase = "reinspect" if job["status"] == "fixed" or latest_fixed_path(job_id, job["orig_name"]).exists() else "inspect"
    report = _load_report(job_id, phase)
    report_findings = {
        str(item.get("id")): item
        for item in (report.get("findings") or [])
        if isinstance(item, dict) and item.get("id")
    }
    findings_rows = connect().execute(
        "SELECT * FROM findings WHERE job_id = ? AND phase = ? ORDER BY severity, category",
        (job_id, phase),
    ).fetchall()
    findings = []
    for r in findings_rows:
        raw_id = _raw_finding_id(job_id, r["id"])
        extra = report_findings.get(raw_id, {})
        autofixable = bool(r["autofixable"])
        rule_id = extra.get("rule_id")
        manual_guide = extra.get("manual_guide")
        if not autofixable and not manual_guide:
            manual_guide = _manual_guide_for(str(rule_id or ""), r["category"])
        if autofixable:
            manual_guide = None
        findings.append(
            decorate_finding(
                {
                    "id": _public_finding_id(job_id, r["id"]),
                    "rule_id": rule_id,
                    "severity": r["severity"],
                    "category": r["category"],
                    "location": loads(r["location_json"], {}),
                    "message": r["message"],
                    "current": r["current_value"],
                    "expected": r["expected_value"],
                    "autofixable": autofixable,
                    "manual_guide": manual_guide,
                }
            )
        )
    job["findings"] = findings
    job["preview"] = loads(job.pop("preview_json"), [])
    job["outline"] = loads(job.pop("outline_json"), [])
    job["has_fixed"] = latest_fixed_path(job_id, job["orig_name"]).exists()
    diagnostics = report.get("diagnostics")
    job["diagnostics"] = diagnostics if isinstance(diagnostics, dict) else None
    job["health_score"] = compute_health_score(findings)
    if job["status"] == "fixed":
        summary = report.get("fix_summary")
        if isinstance(summary, dict):
            job["fix_summary"] = summary
        job["health_score"] = summary.get("after_health_score") if isinstance(summary, dict) and isinstance(summary.get("after_health_score"), dict) else job["health_score"]
    return job


def _load_report(job_id: str, phase: str) -> dict[str, Any]:
    path = report_path(job_id, phase)
    if not path.exists():
        return {}
    try:
        payload = loads(path.read_text(encoding="utf-8"), {})
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def list_jobs(session_id: str) -> list[dict[str, Any]]:
    rows = connect().execute(
        "SELECT id, status, orig_name, created_at, expires_at, profile_id FROM jobs WHERE session_id = ? ORDER BY created_at DESC",
        (session_id,),
    ).fetchall()
    return [row_to_dict(r) for r in rows]


def delete_job(job_id: str, session_id: str | None = None) -> bool:
    job = get_job(job_id, session_id)
    if not job:
        return False
    d = job_dir(job_id)
    if d.exists():
        for p in d.iterdir():
            p.unlink()
        d.rmdir()
    with tx() as db:
        from app.payments.store import release_job_billing_on_removal

        release_job_billing_on_removal(db, job_id)
        db.execute("DELETE FROM findings WHERE job_id = ?", (job_id,))
        db.execute("DELETE FROM ai_rewrites WHERE job_id = ?", (job_id,))
        if session_id is None:
            db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        else:
            db.execute("DELETE FROM jobs WHERE id = ? AND session_id = ?", (job_id, session_id))
    return True


def wait_idle(timeout: float = 30) -> None:
    _jobs.join()
