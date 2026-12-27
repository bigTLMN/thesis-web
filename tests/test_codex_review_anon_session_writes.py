from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.anon import token_hash
from app.config import ANON_COOKIE, DB_PATH


_SQL_WRITE_PREFIXES = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "REPLACE",
    "BEGIN IMMEDIATE",
    "BEGIN EXCLUSIVE",
    "ALTER",
    "DROP",
    "CREATE",
    "VACUUM",
    "REINDEX",
)


def _sql_is_write(sql: object) -> bool:
    text = " ".join(str(sql).split()).upper()
    return text.startswith(_SQL_WRITE_PREFIXES)


def _install_sqlite_write_counter(monkeypatch) -> dict:
    """Count write transactions and mutating SQL on the request path."""
    state = {"tx": 0, "sql": []}
    write_actions = {
        sqlite3.SQLITE_INSERT,
        sqlite3.SQLITE_UPDATE,
        sqlite3.SQLITE_DELETE,
        sqlite3.SQLITE_CREATE_INDEX,
        sqlite3.SQLITE_CREATE_TABLE,
        sqlite3.SQLITE_CREATE_TEMP_INDEX,
        sqlite3.SQLITE_CREATE_TEMP_TABLE,
        sqlite3.SQLITE_CREATE_TEMP_TRIGGER,
        sqlite3.SQLITE_CREATE_TEMP_VIEW,
        sqlite3.SQLITE_CREATE_TRIGGER,
        sqlite3.SQLITE_CREATE_VIEW,
        sqlite3.SQLITE_DROP_INDEX,
        sqlite3.SQLITE_DROP_TABLE,
        sqlite3.SQLITE_DROP_TEMP_INDEX,
        sqlite3.SQLITE_DROP_TEMP_TABLE,
        sqlite3.SQLITE_DROP_TEMP_TRIGGER,
        sqlite3.SQLITE_DROP_TEMP_VIEW,
        sqlite3.SQLITE_DROP_TRIGGER,
        sqlite3.SQLITE_DROP_VIEW,
        sqlite3.SQLITE_ALTER_TABLE,
    }

    def _wrap_cm(original):
        @contextmanager
        def wrapped(*args, **kwargs):
            state["tx"] += 1
            with original(*args, **kwargs) as conn:
                yield conn

        return wrapped

    def authorizer(action, arg1, arg2, dbname, source):
        if action in write_actions:
            state["sql"].append(f"{action}:{arg1}")
        return sqlite3.SQLITE_OK

    def trace(sql):
        if _sql_is_write(sql):
            state["sql"].append(str(sql))

    def wrap_connect(original):
        def wrapped(*args, **kwargs):
            conn = original(*args, **kwargs)
            conn.set_authorizer(authorizer)
            conn.set_trace_callback(trace)
            return conn

        return wrapped

    import app.ai_jobs as aimod
    import app.anon as anonmod
    import app.auth as authmod
    import app.db as dbmod
    import app.main as mainmod
    import app.payments.ecpay as ecpaymod
    import app.payments.newebpay as newebpaymod
    import app.payments.store as storemod
    import app.worker as workermod

    for mod in (
        dbmod,
        anonmod,
        storemod,
        mainmod,
        workermod,
        authmod,
        aimod,
        ecpaymod,
        newebpaymod,
    ):
        if hasattr(mod, "connect"):
            monkeypatch.setattr(mod, "connect", wrap_connect(mod.connect))
        if hasattr(mod, "tx"):
            monkeypatch.setattr(mod, "tx", _wrap_cm(mod.tx))
        if hasattr(mod, "immediate_tx"):
            monkeypatch.setattr(mod, "immediate_tx", _wrap_cm(mod.immediate_tx))
    return state


def _anon_headers(response) -> list[str]:
    getter = getattr(response.headers, "get_list", None)
    if callable(getter):
        values = list(getter("set-cookie"))
    else:
        raw = response.headers.get("set-cookie")
        values = [raw] if raw else []
    return [item for item in values if "thesis_anon=" in item.lower()]


def _session_rows() -> list[tuple]:
    conn = sqlite3.connect(DB_PATH)
    try:
        return conn.execute(
            "SELECT id, token_hash, last_seen, expires_at FROM anon_sessions ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def _session_count() -> int:
    return len(_session_rows())


def _row_for_token(token: str) -> tuple | None:
    conn = sqlite3.connect(DB_PATH)
    try:
        return conn.execute(
            "SELECT id, token_hash, last_seen, expires_at FROM anon_sessions WHERE token_hash = ?",
            (token_hash(token),),
        ).fetchone()
    finally:
        conn.close()


def _update_session(token: str, **fields: str) -> None:
    assignments = ", ".join(f"{name} = ?" for name in fields)
    values = list(fields.values()) + [token_hash(token)]
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(f"UPDATE anon_sessions SET {assignments} WHERE token_hash = ?", values)
        conn.commit()
    finally:
        conn.close()


def test_get_and_head_home_do_not_write_anon_session(app):
    before = _session_count()
    with TestClient(app) as guest:
        home = guest.get("/")
        assert home.status_code == 200
        assert _anon_headers(home) == []
        assert ANON_COOKIE not in {name.lower() for name in guest.cookies.keys()}
        head = guest.head("/")
        assert head.status_code in {200, 405}
        assert _anon_headers(head) == []
    assert _session_count() == before


def test_get_home_with_expired_cookie_does_not_delete_session(app):
    with TestClient(app) as guest:
        created = guest.get("/api/session")
        assert created.status_code == 200
        token = guest.cookies.get(ANON_COOKIE)
        assert token
        expired = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(microsecond=0).isoformat()
        _update_session(token, expires_at=expired, last_seen=expired)
        before = _row_for_token(token)
        assert before is not None

        guest.cookies.set(ANON_COOKIE, token)
        home = guest.get("/")
        assert home.status_code == 200
        after = _row_for_token(token)
        assert after == before


def test_repeated_api_requests_within_touch_interval_skip_sqlite_update_and_cookie(app):
    with TestClient(app) as guest:
        created = guest.get("/api/session")
        assert created.status_code == 200
        token = guest.cookies.get(ANON_COOKIE)
        assert token
        snapshot = _row_for_token(token)
        assert snapshot is not None

        for _ in range(3):
            listed = guest.get("/api/jobs")
            assert listed.status_code == 200, listed.text
            assert _anon_headers(listed) == []
            current = _row_for_token(token)
            assert current == snapshot


def test_stale_session_touch_updates_sqlite_and_refreshes_cookie(app, monkeypatch):
    monkeypatch.setattr("app.anon.ANON_SESSION_TOUCH_INTERVAL_SEC", 3600, raising=False)
    with TestClient(app) as guest:
        created = guest.get("/api/session")
        assert created.status_code == 200
        token = guest.cookies.get(ANON_COOKIE)
        assert token
        stale = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(microsecond=0).isoformat()
        _update_session(token, last_seen=stale)
        before = _row_for_token(token)
        assert before is not None

        listed = guest.get("/api/jobs")
        assert listed.status_code == 200, listed.text
        assert _anon_headers(listed), listed.headers
        after = _row_for_token(token)
        assert after is not None
        assert after[2] != before[2]


def test_payment_refresh_updates_sqlite_and_cookie(app, client):
    token = client.cookies.get(ANON_COOKIE)
    assert token
    before = _row_for_token(token)
    assert before is not None
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    assert _anon_headers(created), created.headers
    paid = client.post(f"/api/billing/mock/pay/{created.json()['id']}")
    assert paid.status_code == 200, paid.text
    after = _row_for_token(token)
    assert after is not None
    assert after[3] != before[3] or after[2] != before[2]
    assert client.cookies.get(ANON_COOKIE) == token


def test_billing_polls_skip_sqlite_writes_when_session_already_current(client, monkeypatch):
    token = client.cookies.get(ANON_COOKIE)
    assert token
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    order_id = created.json()["id"]

    writes = _install_sqlite_write_counter(monkeypatch)

    unpaid_snapshot = _row_for_token(token)
    assert unpaid_snapshot is not None
    for _ in range(3):
        fetched = client.get(f"/api/billing/orders/{order_id}")
        assert fetched.status_code == 200, fetched.text
        assert _row_for_token(token) == unpaid_snapshot
    assert writes["tx"] == 0, writes
    assert writes["sql"] == [], writes

    paid = client.post(f"/api/billing/mock/pay/{order_id}")
    assert paid.status_code == 200, paid.text
    writes["tx"] = 0
    writes["sql"].clear()
    paid_snapshot = _row_for_token(token)
    assert paid_snapshot is not None
    for _ in range(3):
        entitlement = client.get("/api/billing/entitlement")
        assert entitlement.status_code == 200, entitlement.text
        assert entitlement.json()["season_pass"]["active"] is True
        assert _row_for_token(token) == paid_snapshot
        fetched = client.get(f"/api/billing/orders/{order_id}")
        assert fetched.status_code == 200, fetched.text
        assert _row_for_token(token) == paid_snapshot
    assert writes["tx"] == 0, writes
    assert writes["sql"] == [], writes


def test_first_entitlement_poll_extends_short_session_then_skips_writes(client, monkeypatch):
    from app.config import ANON_SESSION_DAYS

    token = client.cookies.get(ANON_COOKIE)
    assert token
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    paid = client.post(f"/api/billing/mock/pay/{created.json()['id']}")
    assert paid.status_code == 200, paid.text

    short_expiry = (datetime.now(timezone.utc) + timedelta(days=ANON_SESSION_DAYS)).replace(microsecond=0).isoformat()
    recent = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    _update_session(token, expires_at=short_expiry, last_seen=recent)
    before = _row_for_token(token)
    assert before is not None

    first = client.get("/api/billing/entitlement")
    assert first.status_code == 200, first.text
    after_first = _row_for_token(token)
    assert after_first is not None
    assert after_first[3] != before[3]

    from app import anon

    writes = {"n": 0}
    original = anon._extend_session_row

    def counted(sess, ttl):
        writes["n"] += 1
        return original(sess, ttl)

    monkeypatch.setattr(anon, "_extend_session_row", counted)
    for _ in range(3):
        entitlement = client.get("/api/billing/entitlement")
        assert entitlement.status_code == 200, entitlement.text
        assert _row_for_token(token) == after_first
    assert writes["n"] == 0
