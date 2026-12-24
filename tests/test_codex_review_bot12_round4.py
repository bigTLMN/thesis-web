from __future__ import annotations

import json
from urllib.parse import parse_qsl

from fastapi.testclient import TestClient

from tests.test_codex_review_bot12 import (
    ECPAY_IV,
    ECPAY_KEY,
    ECPAY_MID,
    NEWEB_IV,
    NEWEB_KEY,
    _create_season_order,
    _ecpay_notify,
    _enable_ecpay,
    _enable_newebpay,
    _order_status,
)
from tests.test_codex_review_bot12_round2 import _asgi_post_path

SITE_HOME = "https://thesis.tmfdesk.com/"
CALLBACK_LIMIT = 64 * 1024


def _entitlement_count(order_id: str) -> int:
    from app.db import connect

    row = connect().execute(
        "SELECT COUNT(*) AS n FROM entitlements WHERE order_id = ?",
        (order_id,),
    ).fetchone()
    return int(row["n"])


def _missing_names(response) -> list[str]:
    body = response.json()
    missing = body.get("missing") or (body.get("detail") or {}).get("missing")
    assert isinstance(missing, list), body
    return [str(item) for item in missing]


def _decrypt_newebpay_trade(checkout: dict) -> dict[str, str]:
    from app.payments.crypto import newebpay_decrypt_trade_info

    fields = (checkout or {}).get("fields") or {}
    trade_info = fields.get("TradeInfo") or ""
    assert trade_info
    plain = newebpay_decrypt_trade_info(trade_info, NEWEB_KEY, NEWEB_IV)
    return dict(parse_qsl(plain, keep_blank_values=True))


def test_mock_pay_rejects_ecpay_order_after_switching_to_mock(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    assert order["provider"] == "ecpay"
    monkeypatch.setenv("PAYMENT_PROVIDER", "mock")
    rejected = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert rejected.status_code in {400, 404}, rejected.text
    assert _order_status(client, order["id"]) == "pending"
    assert _entitlement_count(order["id"]) == 0
    entitlement = client.get("/api/billing/entitlement")
    assert entitlement.status_code == 200, entitlement.text
    assert not (entitlement.json().get("season_pass") or {}).get("active")


def test_mock_pay_rejects_newebpay_order_after_switching_to_mock(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", "https://thesis.tmfdesk.com/api/billing/callback/newebpay")
    order = _create_season_order(client)
    assert order["provider"] == "newebpay"
    monkeypatch.setenv("PAYMENT_PROVIDER", "mock")
    rejected = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert rejected.status_code in {400, 404}, rejected.text
    assert _order_status(client, order["id"]) == "pending"
    assert _entitlement_count(order["id"]) == 0


def test_mock_pay_still_unlocks_mock_provider_order(client):
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    order = created.json()
    assert order["provider"] == "mock"
    paid = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "paid"
    assert _entitlement_count(order["id"]) == 1


def test_newebpay_missing_notify_url_is_not_ready(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    monkeypatch.delenv("NEWEBPAY_NOTIFY_URL", raising=False)
    monkeypatch.delenv("NEWEBPAY_CALLBACK_URL", raising=False)
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 503, created.text
    missing = _missing_names(created)
    assert "NEWEBPAY_NOTIFY_URL" in missing
    dumped = created.text
    assert NEWEB_KEY not in dumped
    assert NEWEB_IV not in dumped
    assert "HashKey" not in dumped


def test_newebpay_callback_missing_notify_url_returns_503(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", "https://thesis.tmfdesk.com/api/billing/callback/newebpay")
    order = _create_season_order(client)
    monkeypatch.delenv("NEWEBPAY_NOTIFY_URL", raising=False)
    monkeypatch.delenv("NEWEBPAY_CALLBACK_URL", raising=False)
    response = client.post("/api/billing/callback/newebpay", data={"Status": "SUCCESS"})
    assert response.status_code == 503, response.text
    missing = _missing_names(response)
    assert "NEWEBPAY_NOTIFY_URL" in missing
    assert _order_status(client, order["id"]) == "pending"


def test_newebpay_checkout_includes_notify_url_and_nonempty_return_url(client, monkeypatch):
    notify = "https://thesis.tmfdesk.com/api/billing/callback/newebpay"
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", notify)
    monkeypatch.delenv("NEWEBPAY_RETURN_URL", raising=False)
    order = _create_season_order(client)
    trade = _decrypt_newebpay_trade(order.get("checkout") or {})
    assert trade.get("NotifyURL") == notify
    return_url = trade.get("ReturnURL") or ""
    assert return_url
    assert return_url == "https://thesis.tmfdesk.com/api/billing/return/newebpay"
    assert return_url != notify


def test_newebpay_checkout_uses_configured_return_url(client, monkeypatch):
    notify = "https://thesis.tmfdesk.com/api/billing/callback/newebpay"
    return_url = "https://thesis.tmfdesk.com/billing/return"
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", notify)
    monkeypatch.setenv("NEWEBPAY_RETURN_URL", return_url)
    order = _create_season_order(client)
    trade = _decrypt_newebpay_trade(order.get("checkout") or {})
    assert trade.get("NotifyURL") == notify
    assert trade.get("ReturnURL") == return_url


def test_ecpay_checkout_return_url_never_empty(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    monkeypatch.delenv("ECPAY_RETURN_URL", raising=False)
    monkeypatch.delenv("ECPAY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ECPAY_ORDER_RESULT_URL", raising=False)
    monkeypatch.delenv("ECPAY_CLIENT_BACK_URL", raising=False)
    order = _create_season_order(client)
    fields = (order.get("checkout") or {}).get("fields") or {}
    assert fields.get("MerchantID") == ECPAY_MID
    assert fields.get("ReturnURL")
    assert fields["ReturnURL"] in {
        SITE_HOME,
        SITE_HOME.rstrip("/"),
        "https://thesis.tmfdesk.com/api/billing/callback/ecpay",
    }
    for optional in ("OrderResultURL", "ClientBackURL"):
        if optional in fields:
            assert fields[optional]


def test_ecpay_checkout_uses_configured_return_and_optional_urls(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    monkeypatch.setenv("ECPAY_RETURN_URL", "https://thesis.tmfdesk.com/api/billing/callback/ecpay")
    monkeypatch.setenv("ECPAY_ORDER_RESULT_URL", "https://thesis.tmfdesk.com/billing/result")
    monkeypatch.setenv("ECPAY_CLIENT_BACK_URL", "https://thesis.tmfdesk.com/billing/back")
    order = _create_season_order(client)
    fields = (order.get("checkout") or {}).get("fields") or {}
    assert fields.get("ReturnURL") == "https://thesis.tmfdesk.com/api/billing/callback/ecpay"
    assert fields.get("OrderResultURL") == "https://thesis.tmfdesk.com/billing/result"
    assert fields.get("ClientBackURL") == "https://thesis.tmfdesk.com/billing/back"
    assert ECPAY_KEY not in json.dumps(order)
    assert ECPAY_IV not in json.dumps(order)


def test_ecpay_callback_rejects_oversized_content_length_before_parse(app, monkeypatch):
    _enable_ecpay(monkeypatch)
    huge = CALLBACK_LIMIT + 1024
    status, consumed = _asgi_post_path(
        app,
        "/api/billing/callback/ecpay",
        [(b"content-type", b"application/json")],
        [b"{" + (b"a" * huge)],
        declared_total=huge + 1,
    )
    assert status == 413
    assert consumed == 0


def test_newebpay_callback_rejects_oversized_stream_without_content_length(app, monkeypatch):
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", "https://thesis.tmfdesk.com/api/billing/callback/newebpay")
    chunk = b"x" * 8192
    chunks = [chunk] * ((CALLBACK_LIMIT // 8192) + 2)
    status, consumed = _asgi_post_path(
        app,
        "/api/billing/callback/newebpay",
        [(b"content-type", b"application/x-www-form-urlencoded")],
        chunks,
        declared_total=None,
    )
    assert status == 413
    assert consumed <= CALLBACK_LIMIT + 8192


def test_ecpay_callback_rejects_too_many_form_fields(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    payload = {f"field_{index}": "v" for index in range(80)}
    payload["CheckMacValue"] = "00"
    response = client.post("/api/billing/callback/ecpay", data=payload)
    assert response.status_code == 413, response.text


def test_newebpay_callback_rejects_too_many_json_fields(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", "https://thesis.tmfdesk.com/api/billing/callback/newebpay")
    payload = {f"field_{index}": "v" for index in range(80)}
    response = client.post("/api/billing/callback/newebpay", json=payload)
    assert response.status_code == 413, response.text


def test_ecpay_callback_under_limit_still_unlocks(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
    paid = client.post("/api/billing/callback/ecpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "paid"


def test_guest_callback_oversized_json_is_413_not_auth_error(app, monkeypatch):
    monkeypatch.setattr("app.main.AUTH_REQUIRED", True)
    _enable_ecpay(monkeypatch)
    huge = json.dumps({"pad": "a" * (CALLBACK_LIMIT + 10)}).encode("utf-8")
    with TestClient(app) as guest:
        response = guest.post(
            "/api/billing/callback/ecpay",
            content=huge,
            headers={"content-type": "application/json"},
        )
    assert response.status_code == 413, response.text
