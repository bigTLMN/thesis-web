from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from tests.test_codex_review_bot12 import (
    _create_season_order,
    _ecpay_notify,
    _enable_ecpay,
    _enable_newebpay,
    _newebpay_notify,
    _order_status,
)
from tests.test_review_fixes import _asgi_post_jobs

SAMPLE_ORAL = "題目：深度學習於光學檢測之應用。研究方法：卷積神經網路實驗法。研究結果：準確率達 96%。"


def _error_text(response) -> str:
    try:
        payload = response.json()
    except Exception:
        return response.text
    detail = payload.get("detail", payload)
    if isinstance(detail, dict):
        return str(detail.get("message") or detail)
    return str(detail)


def _set_cookie_headers(response) -> list[str]:
    if hasattr(response.headers, "get_list"):
        return list(response.headers.get_list("set-cookie"))
    raw = response.headers.get("set-cookie")
    return [raw] if raw else []


def _anon_cookie_headers(response) -> list[str]:
    return [item for item in _set_cookie_headers(response) if "thesis_anon=" in item.lower()]


def _cookie_max_age(header: str) -> int | None:
    match = re.search(r"max-age=(\d+)", header, flags=re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1))


def _asgi_post_path(app, path: str, headers: list[tuple[bytes, bytes]], body_chunks: list[bytes], declared_total: int | None = None):
    sent = {"n": 0}
    chunks = list(body_chunks)

    async def receive():
        if not chunks:
            return {"type": "http.request", "body": b"", "more_body": False}
        body = chunks.pop(0)
        sent["n"] += len(body)
        return {"type": "http.request", "body": body, "more_body": bool(chunks)}

    messages = []

    async def send(message):
        messages.append(message)

    hdrs = [(b"host", b"testserver"), *headers]
    if declared_total is not None:
        hdrs.append((b"content-length", str(declared_total).encode("ascii")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": hdrs,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8798),
    }
    asyncio.run(app(scope, receive, send))
    start = next(m for m in messages if m["type"] == "http.response.start")
    return start["status"], sent["n"]


def test_unset_payment_provider_rejects_order_and_mock_pay(client, monkeypatch):
    created_ok = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created_ok.status_code == 200, created_ok.text
    order_id = created_ok.json()["id"]

    monkeypatch.delenv("PAYMENT_PROVIDER", raising=False)
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 503, created.text
    assert "PAYMENT_PROVIDER" in _error_text(created)

    paid = client.post(f"/api/billing/mock/pay/{order_id}")
    assert paid.status_code == 503, paid.text
    assert "PAYMENT_PROVIDER" in _error_text(paid)
    assert _order_status(client, order_id) == "pending"


def test_unknown_payment_provider_rejects_order_and_mock_pay(client, monkeypatch):
    created_ok = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created_ok.status_code == 200, created_ok.text
    order_id = created_ok.json()["id"]

    monkeypatch.setenv("PAYMENT_PROVIDER", "stripe")
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 503, created.text
    assert "PAYMENT_PROVIDER" in _error_text(created)

    paid = client.post(f"/api/billing/mock/pay/{order_id}")
    assert paid.status_code == 503, paid.text
    assert "PAYMENT_PROVIDER" in _error_text(paid)
    assert _order_status(client, order_id) == "pending"


def test_mock_pay_unavailable_unless_provider_is_mock(client, monkeypatch):
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    order_id = created.json()["id"]

    _enable_ecpay(monkeypatch)
    paid = client.post(f"/api/billing/mock/pay/{order_id}")
    assert paid.status_code in {404, 503}
    assert _order_status(client, order_id) == "pending"

    monkeypatch.setenv("PAYMENT_PROVIDER", "mock")
    paid_ok = client.post(f"/api/billing/mock/pay/{order_id}")
    assert paid_ok.status_code == 200, paid_ok.text
    assert _order_status(client, order_id) == "paid"


def test_ecpay_callback_rejects_order_created_for_newebpay(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("PAYMENT_PROVIDER", "newebpay")
    order = _create_season_order(client)
    assert order["provider"] == "newebpay"
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
    rejected = client.post("/api/billing/callback/ecpay", data=payload)
    assert rejected.status_code in {400, 403, 409}
    assert _order_status(client, order["id"]) == "pending"


def test_newebpay_callback_rejects_order_created_for_ecpay(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("PAYMENT_PROVIDER", "ecpay")
    order = _create_season_order(client)
    assert order["provider"] == "ecpay"
    payload = _newebpay_notify(order_id=order["id"], amount=order["amount_twd"])
    rejected = client.post("/api/billing/callback/newebpay", data=payload)
    assert rejected.status_code in {400, 403, 409}
    assert _order_status(client, order["id"]) == "pending"


def test_season_pass_extends_anon_cookie_and_session(client):
    from app.anon import token_hash
    from app.config import ANON_SESSION_DAYS
    from app.db import connect, row_to_dict
    from app.payments.plans import season_pass_days
    from tests.conftest import grant_season_pass

    grant_season_pass(client)
    refreshed = client.get("/api/billing/entitlement")
    assert refreshed.status_code == 200, refreshed.text
    headers = _anon_cookie_headers(refreshed)
    assert headers, refreshed.headers
    max_age = _cookie_max_age(headers[0])
    remaining = season_pass_days() * 24 * 3600
    assert max_age is not None
    assert max_age >= remaining - 120
    assert max_age >= ANON_SESSION_DAYS * 24 * 3600

    token = client.cookies.get("thesis_anon")
    assert token
    sess = row_to_dict(
        connect().execute("SELECT * FROM anon_sessions WHERE token_hash = ?", (token_hash(token),)).fetchone()
    )
    assert sess
    expires = datetime.fromisoformat(sess["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    min_expiry = datetime.now(timezone.utc) + timedelta(days=season_pass_days()) - timedelta(minutes=5)
    assert expires >= min_expiry


def test_cleanup_keeps_anon_session_during_season_pass(client):
    from app.anon import token_hash
    from app.db import connect, row_to_dict, tx
    from scripts.cleanup import main as cleanup_main
    from tests.conftest import grant_season_pass

    grant_season_pass(client)
    token = client.cookies.get("thesis_anon")
    sess = row_to_dict(
        connect().execute("SELECT * FROM anon_sessions WHERE token_hash = ?", (token_hash(token),)).fetchone()
    )
    assert sess
    past = (datetime.now(timezone.utc) - timedelta(days=8)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute("UPDATE anon_sessions SET expires_at = ? WHERE id = ?", (past, sess["id"]))
    cleanup_main()
    kept = row_to_dict(connect().execute("SELECT * FROM anon_sessions WHERE id = ?", (sess["id"],)).fetchone())
    assert kept is not None


def test_payment_callback_does_not_set_anon_cookie(app, monkeypatch):
    _enable_ecpay(monkeypatch)
    _enable_newebpay(monkeypatch)
    with TestClient(app) as guest:
        ecpay = guest.post("/api/billing/callback/ecpay", data={"RtnCode": "1", "CheckMacValue": "00"})
        assert ecpay.status_code != 401
        assert _anon_cookie_headers(ecpay) == []
        neweb = guest.post("/api/billing/callback/newebpay", data={"Status": "SUCCESS"})
        assert neweb.status_code != 401
        assert _anon_cookie_headers(neweb) == []


def test_payment_callback_does_not_overwrite_existing_anon_cookie(client, monkeypatch):
    original = client.cookies.get("thesis_anon")
    assert original
    _enable_ecpay(monkeypatch)
    response = client.post("/api/billing/callback/ecpay", data={"RtnCode": "1", "CheckMacValue": "00"})
    assert _anon_cookie_headers(response) == []
    assert client.cookies.get("thesis_anon") == original


def test_oral_generate_content_length_over_limit_rejected_before_parse(app):
    from app.config import MAX_UPLOAD_BYTES
    from app.limits import reset_limits

    reset_limits()
    huge = MAX_UPLOAD_BYTES + 512 * 1024
    status, consumed = _asgi_post_path(
        app,
        "/api/oral/generate",
        [(b"content-type", b"multipart/form-data; boundary=----abc")],
        [b"tiny"],
        declared_total=huge,
    )
    assert status == 413
    assert consumed == 0


def test_oral_generate_json_content_length_over_limit_rejected_before_parse(app):
    from app.limits import reset_limits

    reset_limits()
    huge = 2 * 1024 * 1024
    status, consumed = _asgi_post_path(
        app,
        "/api/oral/generate",
        [(b"content-type", b"application/json")],
        [b'{"text":"tiny"}'],
        declared_total=huge,
    )
    assert status == 413
    assert consumed == 0


def test_oral_generate_json_text_over_char_limit_returns_413(client):
    oversized = "論" * 200_001
    response = client.post("/api/oral/generate", json={"text": oversized})
    assert response.status_code == 413, response.text
    detail = _error_text(response)
    assert any(token in detail for token in ("上限", "過大", "超過"))


def test_oral_generate_still_accepts_normal_json(client):
    response = client.post("/api/oral/generate", json={"text": SAMPLE_ORAL})
    assert response.status_code == 200, response.text
    assert len(response.json()["questions"]) == 15


def test_jobs_upload_guard_helper_still_available():
    assert callable(_asgi_post_jobs)
