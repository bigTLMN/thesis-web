from __future__ import annotations

import re
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Any

from fastapi import HTTPException, Request

from app.anon import client_ip
from app.db import connect, tx, utcnow

MAX_INQUIRY_BYTES = 8 * 1024
MAX_SCHOOL_CHARS = 80
MAX_NAME_CHARS = 40
MAX_EMAIL_CHARS = 120
MAX_HEADCOUNT_CHARS = 40
MAX_DETAILS_CHARS = 1000
INQUIRY_RATE_LIMIT = 5
INQUIRY_RATE_WINDOW_SEC = 3600

REQUEST_TYPES: dict[str, str] = {
    "custom_school": "客製學校格式",
    "department_license": "系所團體授權",
    "other": "其他合作",
}

SUCCESS_MESSAGE = "已收到你的詢價需求，我們會依你留下的 Email 與你聯繫。"

_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_lock = threading.Lock()
_hits: dict[str, deque[float]] = defaultdict(deque)


def reset_inquiry_rate() -> None:
    with _lock:
        _hits.clear()


def check_inquiry_rate(ip: str) -> None:
    now = time.time()
    with _lock:
        q = _hits[ip]
        while q and now - q[0] > INQUIRY_RATE_WINDOW_SEC:
            q.popleft()
        if len(q) >= INQUIRY_RATE_LIMIT:
            raise HTTPException(status_code=429, detail="送出次數過多，請稍後再試，或改用 Email 與我們聯繫。")
        q.append(now)


def ensure_inquiry_table() -> None:
    with tx() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pricing_inquiries (
              id TEXT PRIMARY KEY,
              request_type TEXT NOT NULL,
              school_name TEXT NOT NULL,
              contact_name TEXT NOT NULL,
              email TEXT NOT NULL,
              headcount TEXT,
              details TEXT,
              created_at TEXT NOT NULL
            )
            """
        )


async def read_limited_body(request: Request) -> bytes:
    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            if int(raw_length) > MAX_INQUIRY_BYTES:
                raise HTTPException(status_code=413, detail="詢價內容過大，請縮短需求說明後再送出。")
        except ValueError:
            raise HTTPException(status_code=400, detail="請求格式不正確") from None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_INQUIRY_BYTES:
            raise HTTPException(status_code=413, detail="詢價內容過大，請縮短需求說明後再送出。")
        chunks.append(chunk)
    return b"".join(chunks)


def _text(payload: dict[str, Any], key: str, limit: int, label: str, required: bool) -> str:
    value = payload.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail=f"{label}格式不正確")
    value = _CONTROL_RE.sub("", value).strip()
    if required and not value:
        raise HTTPException(status_code=400, detail=f"請填寫{label}")
    if len(value) > limit:
        raise HTTPException(status_code=400, detail=f"{label}請勿超過 {limit} 字")
    return value


def validate_inquiry(payload: Any) -> dict[str, str] | None:
    """Return cleaned fields, or None when the honeypot was filled (silently dropped)."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="請求格式不正確")
    honeypot = payload.get("website", "")
    if honeypot not in ("", None):
        return None
    request_type = payload.get("request_type", "")
    if not isinstance(request_type, str) or request_type not in REQUEST_TYPES:
        raise HTTPException(status_code=400, detail="請選擇需求類型")
    school = _text(payload, "school_name", MAX_SCHOOL_CHARS, "學校／系所名稱", True)
    name = _text(payload, "contact_name", MAX_NAME_CHARS, "聯絡人姓名", True)
    email = _text(payload, "email", MAX_EMAIL_CHARS, "Email", True)
    if not _EMAIL_RE.match(email) or ".." in email:
        raise HTTPException(status_code=400, detail="Email 格式不正確")
    headcount = _text(payload, "headcount", MAX_HEADCOUNT_CHARS, "預估人數", False)
    details = _text(payload, "details", MAX_DETAILS_CHARS, "需求說明", False)
    return {
        "request_type": request_type,
        "school_name": school,
        "contact_name": name,
        "email": email,
        "headcount": headcount,
        "details": details,
    }


def save_inquiry(fields: dict[str, str]) -> str:
    ensure_inquiry_table()
    inquiry_id = uuid.uuid4().hex
    with tx() as conn:
        conn.execute(
            """
            INSERT INTO pricing_inquiries
              (id, request_type, school_name, contact_name, email, headcount, details, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                inquiry_id,
                fields["request_type"],
                fields["school_name"],
                fields["contact_name"],
                fields["email"],
                fields["headcount"] or None,
                fields["details"] or None,
                utcnow(),
            ),
        )
    return inquiry_id


def count_inquiries() -> int:
    ensure_inquiry_table()
    return int(connect().execute("SELECT COUNT(*) FROM pricing_inquiries").fetchone()[0])
