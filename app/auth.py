from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, Request, Response

from app.config import (
    COOKIE_SECURE,
    CSRF_HEADER,
    DATA_DIR,
    INVITES_PATH,
    IP_FAIL_LIMIT,
    IP_WINDOW_MINUTES,
    LOGIN_FAIL_LIMIT,
    LOGIN_LOCK_MINUTES,
    SECRET_PATH,
    SESSION_COOKIE,
    SESSION_HOURS,
)
from app.db import connect, init_db, row_to_dict, tx, utcnow

ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=1)
SESSION_MAX_AGE = SESSION_HOURS * 3600


def _secret() -> bytes:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not SECRET_PATH.exists():
        SECRET_PATH.write_bytes(secrets.token_bytes(32))
        SECRET_PATH.chmod(0o600)
    return SECRET_PATH.read_bytes()


def lookup_hash(code: str) -> str:
    normalized = code.strip()
    return hmac.new(_secret(), normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_secret(value: str) -> str:
    return ph.hash(value)


def verify_secret(hashed: str, value: str) -> bool:
    try:
        return ph.verify(hashed, value)
    except (VerifyMismatchError, Exception):
        return False


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


def client_ip(request: Request) -> str:
    from app.anon import client_ip as _client_ip

    return _client_ip(request)


def ensure_invites() -> None:
    init_db()
    conn = connect()
    count = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if count:
        return
    lines = [
        "# 論文格式健檢初始邀請碼",
        "# 首次登入：輸入邀請碼並自行設定 PIN（至少 6 碼）。",
        "# 之後登入：邀請碼（或帳號 user1–user5）+ PIN。",
        "# 請妥善保管，勿提交至 git。",
        "",
    ]
    with tx() as db:
        for i in range(1, 6):
            user_id = f"user{i}"
            code = secrets.token_urlsafe(18)
            db.execute(
                """
                INSERT INTO users (id, display_name, invite_lookup, invite_hash, pin_hash, created_at)
                VALUES (?, ?, ?, ?, NULL, ?)
                """,
                (user_id, f"使用者{i}", lookup_hash(code), hash_secret(code), utcnow()),
            )
            lines.append(f"{user_id}\t{code}")
    INVITES_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    INVITES_PATH.chmod(0o600)


def _ip_blocked(ip: str) -> bool:
    since = (datetime.now(timezone.utc) - timedelta(minutes=IP_WINDOW_MINUTES)).replace(microsecond=0).isoformat()
    row = connect().execute(
        "SELECT COUNT(*) AS n FROM login_attempts WHERE ip = ? AND ok = 0 AND at >= ?",
        (ip, since),
    ).fetchone()
    return int(row["n"]) >= IP_FAIL_LIMIT


def _record_attempt(ip: str, account: str, ok: bool) -> None:
    with tx() as db:
        db.execute(
            "INSERT INTO login_attempts (ip, account, ok, at) VALUES (?, ?, ?, ?)",
            (ip, account[:80], 1 if ok else 0, utcnow()),
        )


def find_user_by_account(account: str) -> dict[str, Any] | None:
    account = account.strip()
    conn = connect()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (account,)).fetchone()
    if row:
        return row_to_dict(row)
    row = conn.execute("SELECT * FROM users WHERE invite_lookup = ?", (lookup_hash(account),)).fetchone()
    return row_to_dict(row)


def login(account: str, pin: str, request: Request, setup: bool = False) -> dict[str, Any]:
    ip = client_ip(request)
    if _ip_blocked(ip):
        raise HTTPException(status_code=429, detail="此來源登入失敗次數過多，請稍後再試")
    user = find_user_by_account(account)
    dummy = "argon2id$dummy"
    if user is None or user.get("disabled"):
        verify_secret(hash_secret("x"), pin or dummy)
        _record_attempt(ip, account, False)
        raise HTTPException(status_code=401, detail="邀請碼或 PIN 不正確")
    locked_until = _parse_iso(user.get("locked_until"))
    now = datetime.now(timezone.utc)
    if locked_until and locked_until > now:
        raise HTTPException(status_code=423, detail="帳號暫時鎖定，請 15 分鐘後再試")

    needs_setup = not user.get("pin_hash")
    if needs_setup:
        if not pin or len(pin) < 6 or len(pin) > 32:
            raise HTTPException(status_code=400, detail="首次登入請設定 6–32 碼 PIN")
        # Account id cannot be used before PIN is set; require invite code.
        if account.strip() == user["id"]:
            _record_attempt(ip, account, False)
            raise HTTPException(status_code=401, detail="首次登入請使用邀請碼")
        if not verify_secret(user["invite_hash"], account.strip()):
            _fail_user(user["id"])
            _record_attempt(ip, account, False)
            raise HTTPException(status_code=401, detail="邀請碼或 PIN 不正確")
        with tx() as db:
            db.execute(
                "UPDATE users SET pin_hash = ?, failed_count = 0, locked_until = NULL WHERE id = ?",
                (hash_secret(pin), user["id"]),
            )
        _record_attempt(ip, user["id"], True)
        return _issue_session(user["id"], request)

    if not pin:
        raise HTTPException(status_code=400, detail="請輸入 PIN")
    pin_ok = verify_secret(user["pin_hash"], pin)
    invite_ok = True
    if account.strip() != user["id"]:
        invite_ok = verify_secret(user["invite_hash"], account.strip())
    if not (pin_ok and invite_ok):
        _fail_user(user["id"])
        _record_attempt(ip, account, False)
        raise HTTPException(status_code=401, detail="邀請碼或 PIN 不正確")
    with tx() as db:
        db.execute(
            "UPDATE users SET failed_count = 0, locked_until = NULL WHERE id = ?",
            (user["id"],),
        )
    _record_attempt(ip, user["id"], True)
    return _issue_session(user["id"], request)


def _fail_user(user_id: str) -> None:
    conn = connect()
    row = conn.execute("SELECT failed_count FROM users WHERE id = ?", (user_id,)).fetchone()
    count = int(row["failed_count"]) + 1 if row else 1
    locked = None
    if count >= LOGIN_FAIL_LIMIT:
        locked = (datetime.now(timezone.utc) + timedelta(minutes=LOGIN_LOCK_MINUTES)).replace(microsecond=0).isoformat()
        count = 0
    with tx() as db:
        db.execute(
            "UPDATE users SET failed_count = ?, locked_until = ? WHERE id = ?",
            (count, locked, user_id),
        )


def _issue_session(user_id: str, request: Request) -> dict[str, Any]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    sid = uuid.uuid4().hex
    expires = (datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute(
            """
            INSERT INTO sessions (id, user_id, token_hash, csrf_token, expires_at, ip, ua, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sid,
                user_id,
                token_hash(token),
                csrf,
                expires,
                client_ip(request),
                (request.headers.get("user-agent") or "")[:200],
                utcnow(),
            ),
        )
    return {"token": token, "csrf": csrf, "user_id": user_id, "expires_at": expires}


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=SESSION_MAX_AGE,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def get_session(request: Request) -> dict[str, Any] | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = connect().execute(
        "SELECT * FROM sessions WHERE token_hash = ?",
        (token_hash(token),),
    ).fetchone()
    sess = row_to_dict(row)
    if not sess:
        return None
    exp = _parse_iso(sess["expires_at"])
    if not exp or exp < datetime.now(timezone.utc):
        with tx() as db:
            db.execute("DELETE FROM sessions WHERE id = ?", (sess["id"],))
        return None
    user = row_to_dict(connect().execute("SELECT * FROM users WHERE id = ?", (sess["user_id"],)).fetchone())
    if not user or user.get("disabled"):
        return None
    sess["user"] = user
    return sess


def require_user(request: Request) -> dict[str, Any]:
    sess = get_session(request)
    if not sess:
        raise HTTPException(status_code=401, detail="未登入")
    request.state.session = sess
    request.state.user = sess["user"]
    return sess["user"]


def check_csrf(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    header = request.headers.get(CSRF_HEADER)
    sess = getattr(request.state, "session", None) or get_session(request)
    origin = request.headers.get("origin")
    host = request.headers.get("host")
    if origin and host:
        allowed = {f"http://{host}", f"https://{host}"}
        if origin.rstrip("/") not in allowed:
            raise HTTPException(status_code=403, detail="CSRF 檢查失敗")
    if sess:
        if not header or not hmac.compare_digest(header, sess["csrf_token"]):
            raise HTTPException(status_code=403, detail="CSRF 檢查失敗")
        return
    # Login has no session yet: require custom header to block simple cross-site form posts.
    if header != "login":
        raise HTTPException(status_code=403, detail="CSRF 檢查失敗")


def logout(request: Request) -> None:
    sess = get_session(request)
    if sess:
        with tx() as db:
            db.execute("DELETE FROM sessions WHERE id = ?", (sess["id"],))


def public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {"id": user["id"], "display_name": user["display_name"]}
