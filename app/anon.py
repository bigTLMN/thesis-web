from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, Request, Response

from app.config import ANON_COOKIE, ANON_SESSION_DAYS, COOKIE_SECURE
from app.db import connect, row_to_dict, tx, utcnow

ANON_MAX_AGE = ANON_SESSION_DAYS * 24 * 3600
ANON_SESSION_TOUCH_INTERVAL_SEC = 3600
CHECKOUT_COOKIE_BUFFER_SECONDS = 24 * 3600
_LOOPBACK = {"127.0.0.1", "::1"}


def anon_session_touch_interval_sec() -> float:
    raw = (os.environ.get("ANON_SESSION_TOUCH_INTERVAL_SEC") or "").strip()
    if raw:
        try:
            return max(float(raw), 0.0)
        except ValueError:
            pass
    return float(ANON_SESSION_TOUCH_INTERVAL_SEC)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    if peer in _LOOPBACK:
        cf = (request.headers.get("cf-connecting-ip") or "").strip()
        if cf:
            return cf.split(",")[0].strip()[:80]
    return peer or "unknown"


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


def _entitlement_remaining_seconds(owner_id: str) -> int:
    from app.payments.store import paid_entitlement_remaining_seconds

    return paid_entitlement_remaining_seconds(owner_id)


def session_ttl_seconds(owner_id: str) -> int:
    return max(ANON_MAX_AGE, _entitlement_remaining_seconds(owner_id))


def pending_checkout_ttl_seconds(owner_id: str) -> int:
    from app.config import order_pending_ttl_minutes

    pending_window = order_pending_ttl_minutes() * 60 + CHECKOUT_COOKIE_BUFFER_SECONDS
    return max(session_ttl_seconds(owner_id), pending_window)


def set_anon_cookie(response: Response, token: str, max_age: int | None = None) -> None:
    response.set_cookie(
        ANON_COOKIE,
        token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=ANON_MAX_AGE if max_age is None else max(int(max_age), 0),
        path="/",
    )


def _extend_session_row(sess: dict[str, Any], ttl_seconds: int) -> dict[str, Any]:
    expires = (datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute(
            "UPDATE anon_sessions SET last_seen = ?, expires_at = ? WHERE id = ?",
            (utcnow(), expires, sess["id"]),
        )
    sess = dict(sess)
    sess["expires_at"] = expires
    sess["last_seen"] = utcnow()
    return sess


def _session_touch_needed(sess: dict[str, Any], ttl_seconds: int) -> bool:
    interval = anon_session_touch_interval_sec()
    now = datetime.now(timezone.utc)
    last_seen = _parse_iso(sess.get("last_seen"))
    expires = _parse_iso(sess.get("expires_at"))
    if last_seen is None or expires is None:
        return True
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if (now - last_seen).total_seconds() >= interval:
        return True
    new_exp = now + timedelta(seconds=max(int(ttl_seconds), 0))
    if (new_exp - expires).total_seconds() >= interval:
        return True
    return False


def _is_landing_read(request: Request) -> bool:
    return request.url.path == "/" and request.method in {"GET", "HEAD"}


def get_anon_session(request: Request, *, write: bool | None = None) -> dict[str, Any] | None:
    allow_write = (not _is_landing_read(request)) if write is None else bool(write)
    token = request.cookies.get(ANON_COOKIE)
    if not token:
        return None
    row = connect().execute(
        "SELECT * FROM anon_sessions WHERE token_hash = ?",
        (token_hash(token),),
    ).fetchone()
    sess = row_to_dict(row)
    if not sess:
        return None
    exp = _parse_iso(sess["expires_at"])
    now = datetime.now(timezone.utc)
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if not exp or exp < now:
        remaining = _entitlement_remaining_seconds(sess["id"])
        if remaining <= 0:
            if allow_write:
                with tx() as db:
                    db.execute("DELETE FROM anon_sessions WHERE id = ?", (sess["id"],))
            return None
        if allow_write:
            sess = _extend_session_row(sess, session_ttl_seconds(sess["id"]))
    request.state.anon_token = token
    return sess


def issue_anon_session(request: Request) -> tuple[str, dict[str, Any]]:
    token = secrets.token_urlsafe(32)
    sid = uuid.uuid4().hex
    expires = (datetime.now(timezone.utc) + timedelta(days=ANON_SESSION_DAYS)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute(
            """
            INSERT INTO anon_sessions (id, token_hash, expires_at, ip, ua, created_at, last_seen)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sid,
                token_hash(token),
                expires,
                client_ip(request),
                (request.headers.get("user-agent") or "")[:200],
                utcnow(),
                utcnow(),
            ),
        )
    sess = row_to_dict(connect().execute("SELECT * FROM anon_sessions WHERE id = ?", (sid,)).fetchone())
    assert sess is not None
    return token, sess


def ensure_anon_session(request: Request) -> dict[str, Any]:
    existing = getattr(request.state, "anon_session", None)
    if existing:
        return existing
    sess = get_anon_session(request)
    if sess:
        request.state.anon_session = sess
        request.state.new_anon_token = None
        remaining = _entitlement_remaining_seconds(sess["id"])
        ttl = max(ANON_MAX_AGE, remaining)
        request.state.anon_token = getattr(request.state, "anon_token", None) or request.cookies.get(ANON_COOKIE)
        if _session_touch_needed(sess, ttl):
            sess = _extend_session_row(sess, ttl)
            request.state.refresh_anon_cookie = True
            request.state.anon_cookie_max_age = ttl
        else:
            request.state.refresh_anon_cookie = False
        request.state.anon_session = sess
        return sess
    token, sess = issue_anon_session(request)
    request.state.anon_session = sess
    request.state.new_anon_token = token
    request.state.anon_token = token
    request.state.anon_cookie_max_age = ANON_MAX_AGE
    return sess


def require_anon_session(request: Request) -> dict[str, Any]:
    sess = getattr(request.state, "anon_session", None) or get_anon_session(request)
    if not sess:
        sess = ensure_anon_session(request)
    if not sess:
        raise HTTPException(status_code=404, detail="找不到工作階段")
    request.state.anon_session = sess
    return sess


def refresh_anon_session_cookie(
    request: Request,
    owner_id: str,
    ttl_seconds: int | None = None,
    *,
    force_write: bool = False,
) -> None:
    token = getattr(request.state, "anon_token", None) or request.cookies.get(ANON_COOKIE)
    if not token:
        return
    ttl = session_ttl_seconds(owner_id) if ttl_seconds is None else max(int(ttl_seconds), 0)
    sess = getattr(request.state, "anon_session", None)
    if sess and (force_write or _session_touch_needed(sess, ttl)):
        sess = _extend_session_row(sess, ttl)
        request.state.anon_session = sess
    request.state.refresh_anon_cookie = True
    request.state.anon_cookie_max_age = ttl
    request.state.anon_token = token


def refresh_anon_cookie_after_payment(request: Request, owner_id: str) -> None:
    remaining = _entitlement_remaining_seconds(owner_id)
    if remaining <= 0:
        return
    refresh_anon_session_cookie(request, owner_id, ttl_seconds=session_ttl_seconds(owner_id))


def check_origin(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    host = request.headers.get("host")
    if origin and host:
        allowed = {f"http://{host}", f"https://{host}"}
        if origin.rstrip("/") not in allowed:
            raise HTTPException(status_code=403, detail="來源檢查失敗")
