from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_JSX = ROOT / "web" / "src" / "App.jsx"
STYLES = ROOT / "web" / "src" / "styles.css"
INDEX_HTML = ROOT / "web" / "index.html"
REPO_PAGES = ROOT / "seo_pages"
HTML_ACCEPT = {"Accept": "text/html"}
ORAL_ABSTRACT = (
    "本研究探討深度學習於光學檢測之應用，並比較傳統方法與卷積神經網路的瑕疵分類表現。"
)
LOGIN_HTML = """<!DOCTYPE html>
<html lang="zh-Hant-TW">
<head><title>登入會員</title></head>
<body data-tmf-member-page="login">
  <h1>登入會員</h1>
  <p class="tmf-m-hint" role="status">測試期間可使用 admin / admin 登入。</p>
  <form class="tmf-m-form" data-tmf-form="login" method="post" action="/member/login">
    <label for="tmf-account">帳號或 Email</label>
    <input id="tmf-account" name="account">
  </form>
</body>
</html>
"""


@pytest.fixture()
def member_upstream(monkeypatch):
    state = {"handler": None}

    def transport_handler(request: httpx.Request) -> httpx.Response:
        handler = state["handler"]
        if handler is None:
            return httpx.Response(200, json={"ok": True})
        return handler(request)

    def create_client() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(transport_handler),
            follow_redirects=False,
            timeout=httpx.Timeout(15.0, connect=5.0),
        )

    monkeypatch.setattr("app.member_proxy.create_member_client", create_client)
    return state


@pytest.fixture()
def repo_seo_pages(monkeypatch):
    from app.ndltd import pages as ndltd_pages

    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    ndltd_pages.clear_page_caches()
    yield
    ndltd_pages.clear_page_caches()


def test_member_login_html_hides_default_credentials(client, member_upstream):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/member/login"
        return httpx.Response(
            200,
            content=LOGIN_HTML.encode("utf-8"),
            headers={"content-type": "text/html; charset=utf-8"},
        )

    member_upstream["handler"] = handler
    resp = client.get("/member/login?next=%2F")
    assert resp.status_code == 200
    html = resp.text
    assert "登入會員" in html
    assert "帳號或 Email" in html
    assert "測試期間可使用" not in html
    assert "admin / admin" not in html
    assert "admin/admin" not in html.replace(" ", "")


def test_member_html_strips_other_test_credential_hints(client, member_upstream):
    page = (
        "<html><body><p class='tmf-m-hint'>測試帳號：admin 密碼：admin</p>"
        "<p>請使用會員帳號登入。</p></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=page.encode("utf-8"),
            headers={"content-type": "text/html; charset=utf-8"},
        )

    member_upstream["handler"] = handler
    resp = client.get("/member/register")
    assert resp.status_code == 200
    assert "測試帳號" not in resp.text
    assert "admin" not in resp.text
    assert "請使用會員帳號登入。" in resp.text


def test_enabled_secondary_buttons_keep_readable_contrast():
    css = STYLES.read_text(encoding="utf-8")
    compact = css.replace(" ", "").replace("\n", "")
    assert ".btn-secondary{background:var(--canvas);color:var(--text-primary)" in compact
    btn_block = re.search(r"\.btn\{[^}]+\}", compact)
    assert btn_block is not None
    transition = btn_block.group(0)
    assert "color" not in transition.split("transition:", 1)[-1]
    assert "background-color" not in transition.split("transition:", 1)[-1]


def test_mobile_touch_targets_on_formats_topics_schools(client, repo_seo_pages):
    css = client.get("/schools/assets/style.css").text.replace(" ", "")
    assert "min-height:44px" in css
    assert ".fmt-grid" in css or "fmt-grid a" in css
    assert "nav.bc a" in css or "nav.bca" in css
    formats = client.get("/formats/").text.replace(" ", "")
    assert "min-height:44px" in formats or "min-height:44px" in css
    topics = client.get("/topics/").text.replace(" ", "")
    assert "min-height:44px" in topics
    schools = client.get("/schools/").text.replace(" ", "")
    assert "min-height:44px" in schools or "min-height:44px" in css
    topic = client.get("/topics/yu-yan-mo-xing.html").text.replace(" ", "")
    assert "min-height:44px" in topic


def test_skip_link_on_legal_static_and_404_pages(client, repo_seo_pages):
    for path in ("/about", "/privacy", "/terms", "/topics/", "/schools/", "/formats/"):
        html = client.get(path).text
        assert "跳至主要內容" in html, path
        assert 'id="main-content"' in html or "id='main-content'" in html, path
    missing = client.get("/this-page-does-not-exist-qa-r3", headers=HTML_ACCEPT)
    assert missing.status_code == 404
    assert "跳至主要內容" in missing.text
    assert 'id="main-content"' in missing.text


def test_oral_question_keywords_keep_complete_words(client):
    resp = client.post("/api/oral/generate", json={"text": ORAL_ABSTRACT})
    assert resp.status_code == 200, resp.text
    question = resp.json()["questions"][1]["question"]
    assert "卷積神經網路的瑕" not in question
    assert "本研究探討深度學" not in question
    assert "習於光學檢測之應" not in question
    assert "深度學習" in question or "卷積神經網路" in question or "光學檢測" in question


def test_homepage_heading_order_starts_with_h2_after_h1():
    app_src = APP_JSX.read_text(encoding="utf-8")
    index = INDEX_HTML.read_text(encoding="utf-8")
    assert "<h2>先看問題</h2>" in app_src
    assert "<h2>先看問題</h2>" in index
    assert "<h3>先看問題</h3>" not in app_src
    assert "<h3>先看問題</h3>" not in index


def test_header_can_wrap_for_zoom_and_mobile_tabs_stay_nowrap():
    css = STYLES.read_text(encoding="utf-8")
    compact = css.replace(" ", "")
    assert "flex-wrap:wrap" in compact
    assert ".app-header" in css
    assert "white-space:nowrap" in compact
    assert ".mobile-pane-btn" in css


def test_healthz_and_json_404_are_not_stored(client):
    health = client.get("/healthz")
    assert health.status_code == 200
    assert "no-store" in (health.headers.get("cache-control") or "").lower()
    missing = client.get("/this-page-does-not-exist-qa-r3", headers={"Accept": "*/*"})
    assert missing.status_code == 404
    assert missing.headers.get("content-type", "").startswith("application/json")
    assert "no-store" in (missing.headers.get("cache-control") or "").lower()


def test_hashed_frontend_assets_are_immutable(client):
    home = client.get("/").text
    match = re.search(r"/assets/(index-[A-Za-z0-9_-]+\.(?:js|css))", home)
    assert match, home[home.find("/assets/") : home.find("/assets/") + 80]
    asset = client.get(f"/assets/{match.group(1)}")
    assert asset.status_code == 200
    cache = (asset.headers.get("cache-control") or "").lower()
    assert "immutable" in cache
    assert "max-age=" in cache


def test_not_found_page_uses_site_brand_header(client):
    missing = client.get("/missing-r3-chrome", headers=HTML_ACCEPT)
    html = missing.text
    assert "論文格式健檢" in html
    assert "開始健檢" in html
    assert "brand-mark" in html or "app-header" in html or "site-header" in html
