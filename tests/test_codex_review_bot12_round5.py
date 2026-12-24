from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import parse_qsl

import pytest
from fastapi.testclient import TestClient

from tests.test_codex_review_bot12 import (
    _create_season_order,
    _ecpay_notify,
    _enable_ecpay,
    _enable_newebpay,
    _newebpay_notify,
    _order_status,
)
from tests.test_codex_review_bot12_round2 import _anon_cookie_headers, _set_cookie_headers

APP_JSX = Path(__file__).resolve().parents[1] / "web" / "src" / "App.jsx"
ECPAY_RETURN = "/api/billing/return/ecpay"
NEWEB_RETURN = "/api/billing/return/newebpay"
DEFAULT_ORIGIN = "https://thesis.tmfdesk.com"
CROSS_SITE = {"Origin": "https://payment.ecpay.com.tw"}


def _location_path(response) -> str:
    location = response.headers.get("location") or ""
    if location.startswith("http://") or location.startswith("https://"):
        from urllib.parse import urlparse

        parsed = urlparse(location)
        return parsed.path or "/"
    return location


def _decrypt_newebpay_trade(checkout: dict) -> dict[str, str]:
    from app.payments.crypto import newebpay_decrypt_trade_info
    from tests.test_codex_review_bot12 import NEWEB_IV, NEWEB_KEY

    fields = (checkout or {}).get("fields") or {}
    trade_info = fields.get("TradeInfo") or ""
    assert trade_info
    plain = newebpay_decrypt_trade_info(trade_info, NEWEB_KEY, NEWEB_IV)
    return dict(parse_qsl(plain, keep_blank_values=True))


def test_ecpay_browser_return_post_redirects_home(client):
    response = client.post(
        ECPAY_RETURN,
        data={"RtnCode": "1", "MerchantTradeNo": "demo"},
        headers=CROSS_SITE,
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    assert _location_path(response) == "/"


def test_ecpay_browser_return_get_redirects_home(client):
    response = client.get(ECPAY_RETURN, follow_redirects=False)
    assert response.status_code == 303, response.text
    assert _location_path(response) == "/"


def test_newebpay_browser_return_post_redirects_home(client):
    response = client.post(
        NEWEB_RETURN,
        data={"Status": "SUCCESS"},
        headers={"Origin": "https://core.newebpay.com"},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    assert _location_path(response) == "/"


def test_newebpay_browser_return_get_redirects_home(client):
    response = client.get(NEWEB_RETURN, follow_redirects=False)
    assert response.status_code == 303, response.text
    assert _location_path(response) == "/"


def test_ecpay_browser_return_does_not_unlock_order(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
    returned = client.post(
        ECPAY_RETURN,
        data=payload,
        headers=CROSS_SITE,
        follow_redirects=False,
    )
    assert returned.status_code == 303, returned.text
    assert _order_status(client, order["id"]) == "pending"
    entitlement = client.get("/api/billing/entitlement")
    assert entitlement.status_code == 200, entitlement.text
    assert not (entitlement.json().get("season_pass") or {}).get("active")


def test_newebpay_browser_return_does_not_unlock_order(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", f"{DEFAULT_ORIGIN}/api/billing/callback/newebpay")
    order = _create_season_order(client)
    payload = _newebpay_notify(order_id=order["id"], amount=order["amount_twd"])
    returned = client.post(
        NEWEB_RETURN,
        data=payload,
        headers={"Origin": "https://core.newebpay.com"},
        follow_redirects=False,
    )
    assert returned.status_code == 303, returned.text
    assert _order_status(client, order["id"]) == "pending"


def test_browser_return_does_not_create_or_overwrite_anon_cookie(app, client):
    original = client.cookies.get("thesis_anon")
    assert original
    returned = client.post(
        ECPAY_RETURN,
        data={"RtnCode": "1"},
        headers=CROSS_SITE,
        follow_redirects=False,
    )
    assert returned.status_code == 303, returned.text
    assert _anon_cookie_headers(returned) == []
    assert client.cookies.get("thesis_anon") == original

    with TestClient(app) as guest:
        fresh = guest.post(
            NEWEB_RETURN,
            data={"Status": "SUCCESS"},
            headers={"Origin": "https://core.newebpay.com"},
            follow_redirects=False,
        )
        assert fresh.status_code == 303, fresh.text
        assert _anon_cookie_headers(fresh) == []
        assert "thesis_anon" not in {name.lower() for name in guest.cookies.keys()}
        assert all("thesis_anon=" not in item.lower() for item in _set_cookie_headers(fresh))


def test_auth_required_browser_return_skips_login_and_csrf(app, monkeypatch):
    monkeypatch.setattr("app.main.AUTH_REQUIRED", True)
    with TestClient(app) as guest:
        ecpay = guest.post(
            ECPAY_RETURN,
            data={"RtnCode": "1"},
            headers=CROSS_SITE,
            follow_redirects=False,
        )
        assert ecpay.status_code == 303, ecpay.text
        neweb = guest.post(
            NEWEB_RETURN,
            data={"Status": "SUCCESS"},
            headers={"Origin": "https://core.newebpay.com"},
            follow_redirects=False,
        )
        assert neweb.status_code == 303, neweb.text
        blocked = guest.post("/api/billing/orders", json={"plan_id": "season_pass"})
        assert blocked.status_code == 401


def test_homepage_post_still_rejected_for_cross_site(client):
    blocked = client.post("/", data={"RtnCode": "1"}, headers=CROSS_SITE, follow_redirects=False)
    assert blocked.status_code in {403, 405}


def test_ecpay_checkout_defaults_browser_return_to_return_route(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    monkeypatch.delenv("ECPAY_ORDER_RESULT_URL", raising=False)
    monkeypatch.delenv("ECPAY_RETURN_URL", raising=False)
    monkeypatch.delenv("ECPAY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("THESIS_PUBLIC_ORIGIN", raising=False)
    order = _create_season_order(client)
    fields = (order.get("checkout") or {}).get("fields") or {}
    assert fields.get("ReturnURL") == f"{DEFAULT_ORIGIN}/api/billing/callback/ecpay"
    assert fields.get("OrderResultURL") == f"{DEFAULT_ORIGIN}{ECPAY_RETURN}"


def test_ecpay_checkout_uses_configured_public_origin(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    monkeypatch.delenv("ECPAY_ORDER_RESULT_URL", raising=False)
    monkeypatch.delenv("ECPAY_RETURN_URL", raising=False)
    monkeypatch.setenv("THESIS_PUBLIC_ORIGIN", "https://pay.example.test")
    order = _create_season_order(client)
    fields = (order.get("checkout") or {}).get("fields") or {}
    assert fields.get("OrderResultURL") == f"https://pay.example.test{ECPAY_RETURN}"
    assert fields.get("ReturnURL") == "https://pay.example.test/api/billing/callback/ecpay"


def test_newebpay_checkout_defaults_return_url_to_browser_return_route(client, monkeypatch):
    notify = f"{DEFAULT_ORIGIN}/api/billing/callback/newebpay"
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", notify)
    monkeypatch.delenv("NEWEBPAY_RETURN_URL", raising=False)
    monkeypatch.delenv("THESIS_PUBLIC_ORIGIN", raising=False)
    order = _create_season_order(client)
    trade = _decrypt_newebpay_trade(order.get("checkout") or {})
    assert trade.get("NotifyURL") == notify
    assert trade.get("ReturnURL") == f"{DEFAULT_ORIGIN}{NEWEB_RETURN}"
    assert trade.get("ReturnURL") != notify


def test_frontend_queries_entitlement_on_load():
    src = APP_JSX.read_text(encoding="utf-8")
    assert 'api("/api/session")' in src
    assert "refreshBilling()" in src
    start = src.index("async function refreshBilling(")
    body = src[start : src.index("async function refreshEntitlement(")]
    assert "refreshEntitlement(" in body
    entitlement = src[src.index("async function refreshEntitlement(") : src.index("function paymentHint(")]
    assert "/api/billing/entitlement" in entitlement


def test_prepare_test_data_rejects_symlink_without_following(tmp_path):
    from tests.conftest import prepare_test_data_dir

    allowed = tmp_path / "tmp-root"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "keep-me.txt"
    secret.write_text("safe", encoding="utf-8")
    link = allowed / "thesis-monetization-pytest"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"此環境無法建立符號連結：{exc}")

    with pytest.raises(RuntimeError, match="符號連結"):
        prepare_test_data_dir(link, (allowed,))

    assert secret.exists()
    assert secret.read_text(encoding="utf-8") == "safe"
    assert link.is_symlink()


def test_prepare_test_data_rejects_path_outside_allowed_root(tmp_path):
    from tests.conftest import prepare_test_data_dir

    allowed = tmp_path / "tmp-root"
    allowed.mkdir()
    outsider = tmp_path / "not-allowed"
    outsider.mkdir()
    (outsider / "data.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(RuntimeError, match="暫存根目錄"):
        prepare_test_data_dir(outsider, (allowed,))

    assert (outsider / "data.txt").read_text(encoding="utf-8") == "keep"


def test_prepare_test_data_clears_files_under_allowed_root(tmp_path):
    from tests.conftest import prepare_test_data_dir

    allowed = tmp_path / "tmp-root"
    data = allowed / "thesis-monetization-pytest"
    nested = data / "uploads"
    nested.mkdir(parents=True)
    stale = nested / "old.bin"
    stale.write_bytes(b"stale")
    nested_link = nested / "alias.bin"
    try:
        nested_link.symlink_to(stale)
    except OSError as exc:
        pytest.skip(f"此環境無法建立符號連結：{exc}")

    prepare_test_data_dir(data, (allowed,))

    assert data.is_dir()
    assert not data.is_symlink()
    assert (data / "uploads").is_dir()
    assert not stale.exists()
    assert not nested_link.exists()
    assert os.listdir(data / "uploads") == []
