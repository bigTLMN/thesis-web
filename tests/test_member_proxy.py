from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth import hash_secret, lookup_hash
from app.db import connect, init_db, tx, utcnow

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "web" / "index.html"
APP_JSX = ROOT / "web" / "src" / "App.jsx"

UPSTREAM_HOST = "auth.tmfdesk.com"


def _seed_auth_user(account: str = "user1", pin: str = "123456") -> None:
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


def _set_cookie_values(response) -> list[str]:
    getter = getattr(response.headers, "get_list", None)
    if callable(getter):
        return list(getter("set-cookie"))
    raw = response.headers.get("set-cookie")
    return [raw] if raw else []


def _tmf_member_cleared(response) -> bool:
    for value in _set_cookie_values(response):
        lowered = value.lower()
        if not lowered.startswith("tmf_member="):
            continue
        cookie_pair = value.split(";", 1)[0]
        cookie_value = cookie_pair.split("=", 1)[1] if "=" in cookie_pair else ""
        if cookie_value in {"", '""'} or "max-age=0" in lowered:
            return True
    return False


@pytest.fixture()
def upstream(monkeypatch):
    state = {
        "requests": [],
        "handler": None,
    }

    def default_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"ok": True, "path": request.url.path},
            headers={"content-type": "application/json"},
        )

    def transport_handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        handler = state["handler"] or default_handler
        return handler(request)

    def create_client() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(transport_handler),
            follow_redirects=False,
            timeout=httpx.Timeout(15.0, connect=5.0),
        )

    monkeypatch.setattr("app.member_proxy.create_member_client", create_client)
    return state


def test_proxy_member_js(client, upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == UPSTREAM_HOST
        assert request.url.path == "/_member/member.js"
        assert request.url.query == b"v=1"
        return httpx.Response(
            200,
            content=b"window.TMFMember={}",
            headers={"content-type": "application/javascript"},
        )

    upstream["handler"] = handler
    resp = client.get("/_member/member.js?v=1")
    assert resp.status_code == 200, resp.text
    assert resp.content == b"window.TMFMember={}"
    assert resp.headers["content-type"].startswith("application/javascript")
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["x-robots-tag"] == "noindex, nofollow"


def test_proxy_member_login_preserves_redirect_and_cookies(client, upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/member/login"
        return httpx.Response(
            302,
            content=b"",
            headers=[
                ("location", "https://thesis.tmfdesk.com/member/account"),
                ("x-robots-tag", "noindex, nofollow"),
                ("vary", "Cookie"),
                ("set-cookie", "tmf_member=abc; Path=/; Domain=.tmfdesk.com; HttpOnly; Secure; SameSite=Lax"),
                ("set-cookie", "tmf_csrf=xyz; Path=/; Secure; SameSite=Lax"),
            ],
        )

    upstream["handler"] = handler
    resp = client.get("/member/login", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == "https://thesis.tmfdesk.com/member/account"
    assert resp.headers["x-robots-tag"] == "noindex, nofollow"
    assert resp.headers["vary"] == "Cookie"
    assert resp.headers["cache-control"] == "no-store"
    cookies = _set_cookie_values(resp)
    assert any(item.startswith("tmf_member=abc") for item in cookies)
    assert any(item.startswith("tmf_csrf=xyz") for item in cookies)
    assert not any("," in item and "tmf_member=" in item and "tmf_csrf=" in item for item in cookies)


def test_proxy_auth_register_forwards_headers_and_body(client, upstream):
    body = b'{"email":"a@example.com","password":"secret"}'

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/auth/register"
        assert request.content == body
        assert request.headers["x-tmf-site"] == "thesis"
        assert request.headers["x-forwarded-host"] == "thesis.tmfdesk.com"
        assert "tmf_member=cookie-value" in request.headers.get("cookie", "")
        assert request.headers["origin"] == "http://testserver"
        assert request.headers["content-type"] == "application/json"
        assert "cf-connecting-ip" not in request.headers
        assert request.headers["x-tmf-client-ip"] == "203.0.113.9"
        assert request.headers["x-forwarded-for"] == "203.0.113.9"
        assert request.headers["x-tmf-csrf"] == "csrf-token"
        return httpx.Response(201, json={"ok": True}, headers={"content-type": "application/json"})

    upstream["handler"] = handler
    resp = client.post(
        "/api/auth/register",
        content=body,
        headers={
            "Cookie": "tmf_member=cookie-value",
            "Origin": "http://testserver",
            "Content-Type": "application/json",
            "CF-Connecting-IP": "203.0.113.9",
            "X-TMF-CSRF": "csrf-token",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["ok"] is True
    assert resp.headers["cache-control"] == "no-store"


def test_proxy_auth_login_when_auth_not_required(client, upstream):
    body = b'{"email":"a@example.com","password":"secret"}'

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/auth/login"
        assert request.content == body
        assert request.headers["x-tmf-site"] == "thesis"
        return httpx.Response(
            200,
            json={"ok": True},
            headers=[
                ("content-type", "application/json"),
                ("set-cookie", "tmf_member=logged-in; Path=/; Domain=.tmfdesk.com; HttpOnly; Secure; SameSite=Lax"),
            ],
        )

    upstream["handler"] = handler
    resp = client.post(
        "/api/auth/login",
        content=body,
        headers={"Content-Type": "application/json", "Origin": "http://testserver"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert any(item.startswith("tmf_member=logged-in") for item in _set_cookie_values(resp))


def test_proxy_auth_me(client, upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/auth/me"
        assert "tmf_member=session" in request.headers.get("cookie", "")
        return httpx.Response(200, json={"email": "a@example.com"})

    upstream["handler"] = handler
    resp = client.get("/api/auth/me", headers={"Cookie": "tmf_member=session"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == "a@example.com"
    assert resp.headers["cache-control"] == "no-store"


def test_proxy_newebpay_plans_checkout_notify_and_return(client, upstream):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.content))
        return httpx.Response(200, json={"ok": True, "path": request.url.path})

    upstream["handler"] = handler

    plans = client.get("/api/billing/newebpay/plans")
    assert plans.status_code == 200, plans.text
    checkout = client.post(
        "/api/billing/newebpay/checkout",
        json={"plan_id": "season_pass"},
        headers={"Origin": "http://testserver"},
    )
    assert checkout.status_code == 200, checkout.text
    notify = client.post(
        "/api/billing/newebpay/notify",
        content=b"Status=SUCCESS&MerchantOrderNo=abc",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert notify.status_code == 200, notify.text
    returned = client.post(
        "/api/billing/newebpay/return",
        content=b"Status=SUCCESS",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": "https://ccore.newebpay.com",
        },
    )
    assert returned.status_code == 200, returned.text
    assert ("GET", "/api/billing/newebpay/plans", b"") in [(m, p, c) for m, p, c in seen]
    assert any(item[0] == "POST" and item[1] == "/api/billing/newebpay/checkout" for item in seen)
    assert any(
        item[0] == "POST" and item[1] == "/api/billing/newebpay/notify" and item[2] == b"Status=SUCCESS&MerchantOrderNo=abc"
        for item in seen
    )
    assert any(item[0] == "POST" and item[1] == "/api/billing/newebpay/return" for item in seen)


def test_newebpay_notify_allowed_without_origin_when_auth_required(app, upstream, monkeypatch):
    monkeypatch.setattr("app.main.AUTH_REQUIRED", True)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/billing/newebpay/notify"
        return httpx.Response(200, text="OK")

    upstream["handler"] = handler
    with TestClient(app) as guest:
        resp = guest.post(
            "/api/billing/newebpay/notify",
            content=b"Status=SUCCESS",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 200, resp.text
        blocked = guest.get("/api/billing/orders")
        assert blocked.status_code == 401


def test_proxy_http_error_returns_502(client, upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("upstream down", request=request)

    upstream["handler"] = handler
    resp = client.get("/api/auth/me")
    assert resp.status_code == 502
    assert resp.json()["detail"] == "會員服務暫時無法連線，請稍後再試"
    assert resp.headers["cache-control"] == "no-store"


def test_logout_clears_tmf_member_when_auth_not_required(client, upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/auth/logout"
        return httpx.Response(200, json={"ok": True})

    upstream["handler"] = handler
    client.cookies.set("tmf_member", "session-token")
    resp = client.post("/api/auth/logout", headers={"Origin": "http://testserver"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert _tmf_member_cleared(resp)
    assert resp.headers["cache-control"] == "no-store"
    assert any(req.url.path == "/api/auth/logout" for req in upstream["requests"])


def test_logout_without_tmf_member_cookie_still_clears_cookie(client, upstream):
    resp = client.post("/api/auth/logout", headers={"Origin": "http://testserver"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert _tmf_member_cleared(resp)
    assert resp.headers["cache-control"] == "no-store"
    assert upstream["requests"] == []


def test_logout_preserves_invite_login_and_clears_tmf_member_when_auth_required(app, upstream, monkeypatch):
    monkeypatch.setattr("app.main.AUTH_REQUIRED", True)
    _seed_auth_user()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/auth/logout"
        return httpx.Response(200, json={"ok": True})

    upstream["handler"] = handler
    with TestClient(app) as guest:
        login = guest.post(
            "/api/auth/login",
            json={"account": "user1", "pin": "123456"},
            headers={"X-Thesis-CSRF": "login"},
        )
        assert login.status_code == 200, login.text
        csrf = login.json()["csrf"]
        guest.cookies.set("tmf_member", "session-token")
        resp = guest.post("/api/auth/logout", headers={"X-Thesis-CSRF": csrf})
        assert resp.status_code == 200, resp.text
        assert resp.json()["ok"] is True
        cookies = _set_cookie_values(resp)
        assert any(item.lower().startswith("thesis_session=") for item in cookies)
        assert _tmf_member_cleared(resp)
        status = guest.get("/api/auth/status")
        assert status.json()["authenticated"] is False


def test_invite_login_stays_local_when_auth_required(app, upstream, monkeypatch):
    monkeypatch.setattr("app.main.AUTH_REQUIRED", True)
    _seed_auth_user()
    with TestClient(app) as guest:
        login = guest.post(
            "/api/auth/login",
            json={"account": "user1", "pin": "123456"},
            headers={"X-Thesis-CSRF": "login"},
        )
        assert login.status_code == 200, login.text
        assert login.json()["ok"] is True
        assert "csrf" in login.json()
        assert upstream["requests"] == []


def test_billing_orders_get_proxies_with_member_signals_and_stays_local_otherwise(client, upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/billing/orders"
        return httpx.Response(200, json={"source": "member-service", "orders": []})

    upstream["handler"] = handler

    local = client.get("/api/billing/orders")
    assert local.status_code == 200, local.text
    assert "orders" in local.json()
    assert local.json().get("source") != "member-service"
    assert upstream["requests"] == []

    anon_with_query_and_referer = client.get(
        "/api/billing/orders?order=abc",
        headers={"Referer": "https://thesis.tmfdesk.com/member/result"},
    )
    assert anon_with_query_and_referer.status_code == 200, anon_with_query_and_referer.text
    assert anon_with_query_and_referer.json().get("source") != "member-service"
    assert upstream["requests"] == []

    proxied_cookie = client.get(
        "/api/billing/orders?order=abc",
        headers={"Cookie": "tmf_member=session"},
    )
    assert proxied_cookie.status_code == 200, proxied_cookie.text
    assert proxied_cookie.json()["source"] == "member-service"
    assert any(req.url.query == b"order=abc" for req in upstream["requests"])


def test_billing_orders_post_still_503_when_payment_provider_unset(client, monkeypatch):
    monkeypatch.delenv("PAYMENT_PROVIDER", raising=False)
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 503, created.text


def test_csp_allows_newebpay_form_action(client):
    resp = client.get("/api/session")
    csp = resp.headers["content-security-policy"]
    assert "form-action 'self' https://ccore.newebpay.com https://core.newebpay.com https://payment-stage.ecpay.com.tw https://payment.ecpay.com.tw" in csp
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    assert "connect-src 'self'" in csp


def test_frontend_embeds_member_widget_sources():
    index_html = INDEX_HTML.read_text(encoding="utf-8")
    app_jsx = APP_JSX.read_text(encoding="utf-8")
    assert "/_member/member.css?v=1" in index_html
    assert "/_member/member.js?v=1" in index_html
    assert 'data-site="thesis"' in index_html
    assert "data-tmf-member-slot" in app_jsx
    assert "TMFMember" in app_jsx
    assert "refresh" in app_jsx


def test_proxy_rejects_path_traversal(client, upstream):
    for bad_path in (
        "/member/%2e%2e/api/billing/orders",
        "/_member/%2e%2e/secret",
        "/member/..%2fadmin",
        "/_member/a%5cb",
    ):
        resp = client.get(bad_path)
        assert resp.status_code == 400, (bad_path, resp.status_code, resp.text)
        assert resp.headers.get("cache-control") == "no-store"
    assert upstream["requests"] == []


def test_logout_csrf_failure_does_not_clear_tmf_member_cookie(client, upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "CSRF failed"})

    upstream["handler"] = handler
    client.cookies.set("tmf_member", "valid-session")
    resp = client.post("/api/auth/logout", headers={"Origin": "http://testserver"})
    assert resp.status_code == 403, resp.text
    set_cookies = resp.headers.get_list("set-cookie")
    assert not any(c.lower().startswith("tmf_member=") for c in set_cookies), set_cookies
