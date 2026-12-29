from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from tests.test_codex_review_bot12 import (
    ECPAY_IV,
    ECPAY_KEY,
    _create_season_order,
    _ecpay_notify,
    _enable_ecpay,
    _order_status,
)
from tests.test_codex_review_bot12_round2 import (
    _anon_cookie_headers,
    _cookie_max_age,
)

API_JS = Path(__file__).resolve().parents[1] / "web" / "src" / "api.js"
APP_JSX = Path(__file__).resolve().parents[1] / "web" / "src" / "App.jsx"
ORAL_PANEL = Path(__file__).resolve().parents[1] / "web" / "src" / "OralPanel.jsx"
MAIN_PY = Path(__file__).resolve().parents[1] / "app" / "main.py"


def _entitlement_count(order_id: str) -> int:
    from app.db import connect

    row = connect().execute(
        "SELECT COUNT(*) AS n FROM entitlements WHERE order_id = ?",
        (order_id,),
    ).fetchone()
    return int(row["n"])


def _ecpay_notify_with_simulate_key(
    *,
    order_id: str,
    amount: int | str,
    simulate_key: str,
    simulate_paid: str,
) -> dict[str, str]:
    from app.payments.crypto import ecpay_check_mac_value

    payload = {
        "MerchantID": "TESTMID",
        "MerchantTradeNo": order_id[:20],
        "CustomField1": order_id,
        "RtnCode": "1",
        "RtnMsg": "交易成功",
        "TradeNo": "ECPAYTRADE001",
        "TradeAmt": str(amount),
        "PaymentDate": "2026/12/24 12:00:00",
        "PaymentType": "Credit_CreditCard",
        "TradeDate": "2026/12/24 11:59:00",
        simulate_key: simulate_paid,
    }
    payload["CheckMacValue"] = ecpay_check_mac_value(payload, ECPAY_KEY, ECPAY_IV)
    return payload


def _seed_auth_user(account: str = "user1", pin: str = "123456") -> None:
    from app.auth import hash_secret, lookup_hash
    from app.db import connect, init_db, tx, utcnow

    init_db()
    existing = connect().execute("SELECT id FROM users WHERE id = ?", (account,)).fetchone()
    with tx() as db:
        db.execute("DELETE FROM sessions")
        if existing:
            db.execute(
                "UPDATE users SET pin_hash = ?, failed_count = 0, locked_until = NULL, disabled = 0 WHERE id = ?",
                (hash_secret(pin), account),
            )
        else:
            db.execute(
                """
                INSERT INTO users (id, display_name, invite_lookup, invite_hash, pin_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (account, "測試使用者", lookup_hash(account), hash_secret("invite-not-used"), hash_secret(pin), utcnow()),
            )


def test_ecpay_simulate_paid_title_case_never_unlocks(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"], simulate_paid="1")
    paid = client.post("/api/billing/callback/ecpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "pending"
    assert _entitlement_count(order["id"]) == 0


def test_ecpay_simulate_paid_lowercase_never_unlocks(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify_with_simulate_key(
        order_id=order["id"],
        amount=order["amount_twd"],
        simulate_key="simulatepaid",
        simulate_paid="1",
    )
    paid = client.post("/api/billing/callback/ecpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "pending"
    assert _entitlement_count(order["id"]) == 0


def test_ecpay_simulate_paid_zero_still_unlocks(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"], simulate_paid="0")
    paid = client.post("/api/billing/callback/ecpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "paid"


def test_oral_long_digit_run_finishes_quickly(client):
    from app.oral import analyze_thesis_text

    text = "1" * 20_000
    started = time.perf_counter()
    info = analyze_thesis_text(text)
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0, f"analyze_thesis_text took {elapsed:.3f}s"
    assert info["topic"]

    started = time.perf_counter()
    response = client.post("/api/oral/generate", json={"text": text})
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0, f"/api/oral/generate took {elapsed:.3f}s"
    assert response.status_code == 200, response.text
    assert len(response.json()["questions"]) == 15


def test_oral_generate_runs_cpu_work_in_threadpool():
    src = MAIN_PY.read_text(encoding="utf-8")
    start = src.index("async def oral_generate(")
    body = src[start : src.index("\n@app.", start) if "\n@app." in src[start + 1 :] else len(src)]
    if "\nif WEB_DIST.exists()" in body:
        body = body[: body.index("\nif WEB_DIST.exists()")]
    assert "run_in_threadpool" in body
    assert "generate_oral_questions" in body


def test_mock_pay_extends_anon_cookie_on_pay_response(client):
    from app.anon import token_hash
    from app.config import ANON_SESSION_DAYS
    from app.db import connect, row_to_dict
    from app.payments.plans import season_pass_days

    original = client.cookies.get("thesis_anon")
    assert original
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    paid = client.post(f"/api/billing/mock/pay/{created.json()['id']}")
    assert paid.status_code == 200, paid.text
    headers = _anon_cookie_headers(paid)
    assert headers, paid.headers
    assert original in headers[0]
    max_age = _cookie_max_age(headers[0])
    remaining = season_pass_days() * 24 * 3600
    assert max_age is not None
    assert max_age >= remaining - 120
    assert max_age >= ANON_SESSION_DAYS * 24 * 3600
    assert client.cookies.get("thesis_anon") == original

    sess = row_to_dict(
        connect().execute("SELECT * FROM anon_sessions WHERE token_hash = ?", (token_hash(original),)).fetchone()
    )
    assert sess
    expires = datetime.fromisoformat(sess["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    min_expiry = datetime.now(timezone.utc) + timedelta(days=season_pass_days()) - timedelta(minutes=5)
    assert expires >= min_expiry

    entitlement = client.get("/api/billing/entitlement")
    assert entitlement.status_code == 200, entitlement.text
    assert entitlement.json()["season_pass"]["active"] is True
    assert client.cookies.get("thesis_anon") == original


def test_payment_callback_still_does_not_set_anon_cookie_after_paid(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    original = client.cookies.get("thesis_anon")
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
    paid = client.post("/api/billing/callback/ecpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _anon_cookie_headers(paid) == []
    assert client.cookies.get("thesis_anon") == original


def test_frontend_mock_pay_keeps_same_cookie_credentials():
    api_src = API_JS.read_text(encoding="utf-8")
    app_src = APP_JSX.read_text(encoding="utf-8")
    assert 'credentials: "include"' in api_src
    start = app_src.index("async function mockPay(")
    body = app_src[start : app_src.index("async function runUnlockFix(")]
    assert 'api(`/api/billing/mock/pay/${orderId}`' in body
    assert "document.cookie" not in body
    assert "thesis_anon" not in body


def test_frontend_attaches_csrf_header_for_mutating_requests():
    src = API_JS.read_text(encoding="utf-8")
    assert "X-Thesis-CSRF" in src
    assert "/api/auth/status" in src


def test_new_post_and_delete_requests_go_through_api_helper():
    app_src = APP_JSX.read_text(encoding="utf-8")
    oral_src = ORAL_PANEL.read_text(encoding="utf-8")
    assert 'api("/api/billing/orders"' in app_src
    assert 'api(`/api/jobs/${requestJobId}/unlock-fix`' in app_src
    assert 'api(`/api/jobs/${deletedId}`' in app_src and 'method: "DELETE"' in app_src
    assert 'api("/api/oral/generate"' in oral_src
    assert "fetch(" not in oral_src


def test_auth_required_logged_in_new_apis_accept_csrf(app, monkeypatch):
    monkeypatch.setattr("app.main.AUTH_REQUIRED", True)
    monkeypatch.setenv("PAYMENT_PROVIDER", "mock")
    _seed_auth_user()
    with TestClient(app) as guest:
        login = guest.post(
            "/api/auth/login",
            json={"account": "user1", "pin": "123456"},
            headers={"X-Thesis-CSRF": "login"},
        )
        assert login.status_code == 200, login.text
        csrf = login.json()["csrf"]
        missing = guest.post("/api/billing/orders", json={"plan_id": "season_pass"})
        assert missing.status_code == 403, missing.text
        created = guest.post(
            "/api/billing/orders",
            json={"plan_id": "season_pass"},
            headers={"X-Thesis-CSRF": csrf},
        )
        assert created.status_code == 200, created.text
        oral_blocked = guest.post("/api/oral/generate", json={"text": "題目：測試論文主題與研究方法說明。"})
        assert oral_blocked.status_code == 403, oral_blocked.text
        oral_ok = guest.post(
            "/api/oral/generate",
            json={"text": "題目：測試論文主題與研究方法說明。"},
            headers={"X-Thesis-CSRF": csrf},
        )
        assert oral_ok.status_code == 200, oral_ok.text


def test_duplicate_ecpay_callback_creates_single_entitlement(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
    first = client.post("/api/billing/callback/ecpay", data=payload)
    second = client.post("/api/billing/callback/ecpay", data=payload)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert _order_status(client, order["id"]) == "paid"
    assert _entitlement_count(order["id"]) == 1


def test_concurrent_ecpay_callbacks_create_single_entitlement(app, monkeypatch):
    from app.db import init_db, tx
    from app.limits import reset_limits

    _enable_ecpay(monkeypatch)
    reset_limits()
    init_db()
    with tx() as db:
        db.execute("DELETE FROM entitlements")
        db.execute("DELETE FROM orders")

    with TestClient(app) as client:
        client.get("/api/session")
        order = _create_season_order(client)
        payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
        cookie = client.cookies.get("thesis_anon")

    barrier = threading.Barrier(8)

    def _notify() -> int:
        with TestClient(app) as worker:
            if cookie:
                worker.cookies.set("thesis_anon", cookie)
            barrier.wait(timeout=5)
            response = worker.post("/api/billing/callback/ecpay", data=payload)
            return response.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(lambda _: _notify(), range(8)))
    assert all(code == 200 for code in statuses), statuses
    assert _entitlement_count(order["id"]) == 1
    from app.db import connect, row_to_dict

    row = row_to_dict(connect().execute("SELECT status FROM orders WHERE id = ?", (order["id"],)).fetchone())
    assert row and row["status"] == "paid"


def test_entitlements_order_id_unique_index_exists(app):
    from app.db import connect, init_db

    init_db()
    rows = connect().execute("PRAGMA index_list(entitlements)").fetchall()
    unique_order = False
    for row in rows:
        name = row["name"] if "name" in row.keys() else row[1]
        unique = row["unique"] if "unique" in row.keys() else row[2]
        if not unique:
            continue
        cols = connect().execute(f"PRAGMA index_info({name})").fetchall()
        col_names = [item["name"] if "name" in item.keys() else item[2] for item in cols]
        if col_names == ["order_id"]:
            unique_order = True
    assert unique_order
