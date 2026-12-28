from __future__ import annotations

import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Any

from fastapi import HTTPException, Request

from app.anon import client_ip
from app.db import connect, tx, utcnow
from app.engine.profile import BUILTIN_ORDER
from app.format_pages import FORMAT_SLUGS

# 自家事件追蹤：只接受白名單事件與欄位，不儲存 IP、Cookie、Email、檔名或論文內容。
MAX_EVENT_BYTES = 2 * 1024
EVENT_RATE_LIMIT = 60
EVENT_RATE_WINDOW_SEC = 60
QA_HEADER = "x-thesis-qa"

EVENT_ALLOWLIST: frozenset[str] = frozenset(
    {
        "format_landing_cta_click",
        "preset_selected",
        "check_completed",
        "result_png_downloaded",
        "result_summary_copied",
    }
)
ALLOWED_FIELDS: frozenset[str] = frozenset({"event", "preset", "slug", "is_qa"})
PRESET_ALLOWLIST: frozenset[str] = frozenset(BUILTIN_ORDER) | {"custom"}
MAX_FIELD_CHARS = 40

_lock = threading.Lock()
_hits: dict[str, deque[float]] = defaultdict(deque)


def reset_event_rate() -> None:
    with _lock:
        _hits.clear()


def check_event_rate(ip: str) -> None:
    now = time.time()
    with _lock:
        if len(_hits) > 5000:
            for key in [k for k, q in _hits.items() if not q or now - q[-1] > EVENT_RATE_WINDOW_SEC]:
                _hits.pop(key, None)
        q = _hits[ip]
        while q and now - q[0] > EVENT_RATE_WINDOW_SEC:
            q.popleft()
        if len(q) >= EVENT_RATE_LIMIT:
            raise HTTPException(status_code=429, detail="事件送出次數過多")
        q.append(now)


def ensure_event_table() -> None:
    with tx() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS site_events (
              id TEXT PRIMARY KEY,
              event_name TEXT NOT NULL,
              preset_id TEXT,
              format_slug TEXT,
              is_qa INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_site_events_qa_name ON site_events (is_qa, event_name)"
        )


async def read_limited_event_body(request: Request) -> bytes:
    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            if int(raw_length) > MAX_EVENT_BYTES:
                raise HTTPException(status_code=413, detail="事件內容過大")
        except ValueError:
            raise HTTPException(status_code=400, detail="請求格式不正確") from None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_EVENT_BYTES:
            raise HTTPException(status_code=413, detail="事件內容過大")
        chunks.append(chunk)
    return b"".join(chunks)


def _optional_choice(payload: dict[str, Any], key: str, allowed: frozenset[str]) -> str | None:
    value = payload.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > MAX_FIELD_CHARS or value not in allowed:
        raise HTTPException(status_code=400, detail=f"{key} 不在允許清單")
    return value


def _truthy_marker(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes"}


def validate_event(payload: Any, request: Request) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="請求格式不正確")
    extra = set(payload) - ALLOWED_FIELDS
    if extra:
        raise HTTPException(status_code=400, detail="包含不允許的欄位")
    event = payload.get("event")
    if not isinstance(event, str) or len(event) > MAX_FIELD_CHARS or event not in EVENT_ALLOWLIST:
        raise HTTPException(status_code=400, detail="事件名稱不在允許清單")
    preset = _optional_choice(payload, "preset", PRESET_ALLOWLIST)
    slug = _optional_choice(payload, "slug", FORMAT_SLUGS)
    is_qa = payload.get("is_qa", False)
    if not isinstance(is_qa, bool):
        raise HTTPException(status_code=400, detail="is_qa 格式不正確")
    qa = (
        is_qa
        or _truthy_marker(request.headers.get(QA_HEADER))
        or _truthy_marker(request.query_params.get("qa"))
    )
    return {"event": event, "preset": preset, "slug": slug, "is_qa": 1 if qa else 0}


def save_event(fields: dict[str, Any]) -> None:
    ensure_event_table()
    with tx() as conn:
        conn.execute(
            """
            INSERT INTO site_events (id, event_name, preset_id, format_slug, is_qa, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                uuid.uuid4().hex,
                fields["event"],
                fields["preset"],
                fields["slug"],
                int(fields["is_qa"]),
                utcnow(),
            ),
        )


def event_counts(include_qa: bool = False) -> dict[str, int]:
    """依事件名稱統計；預設排除 QA／自動化流量。"""
    ensure_event_table()
    sql = "SELECT event_name, COUNT(*) FROM site_events"
    if not include_qa:
        sql += " WHERE is_qa = 0"
    sql += " GROUP BY event_name"
    return {str(row[0]): int(row[1]) for row in connect().execute(sql).fetchall()}
