from __future__ import annotations

import socket
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_JSX = ROOT / "web" / "src" / "App.jsx"
NDLTD_JSX = ROOT / "web" / "src" / "NdltdSearchPanel.jsx"
API_JS = ROOT / "web" / "src" / "api.js"
REPO_PAGES = ROOT / "seo_pages"
LOGIN_HTML = """<!DOCTYPE html>
<html lang="zh-Hant-TW">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>登入會員</title>
  <link rel="stylesheet" href="/_member/member.css">
</head>
<body data-tmf-member-page="login">
  <main class="tmf-m-main">
    <section class="tmf-m-card">
      <h1>登入會員</h1>
      <form class="tmf-m-form" data-tmf-form="login" method="post" action="/member/login">
        <label class="tmf-m-label" for="tmf-account">帳號或 Email</label>
        <input class="tmf-m-input" id="tmf-account" name="account">
        <label class="tmf-m-label" for="tmf-password">密碼</label>
        <div class="tmf-m-password">
          <input class="tmf-m-input" id="tmf-password" name="password" type="password">
          <button class="tmf-m-toggle" type="button">顯示</button>
        </div>
        <button class="tmf-m-btn" type="submit">登入</button>
      </form>
      <p class="tmf-m-foot">還沒有帳號？ <a href="/member/register">免費註冊</a></p>
    </section>
  </main>
</body>
</html>
"""
MEMBER_CSS = """
.tmf-m-input{width:100%;padding:10px 12px;font:inherit}
.tmf-m-toggle{padding:10px 12px}
.tmf-m-btn{padding:12px 16px}
.tmf-m-foot a{color:#2563EB}
.tmf-m-password{display:flex;gap:8px;align-items:center}
"""


def _job_poll_effect(src: str) -> str:
    start = src.index('if (!job || !["queued", "inspecting", "fixing"].includes(job.status)) return')
    end = src.index("}, [job]);", start)
    return src[start:end]


def test_job_poll_stops_on_permanent_lookup_errors():
    src = APP_JSX.read_text(encoding="utf-8")
    poll = _job_poll_effect(src)
    assert "setInterval" not in poll
    assert "setTimeout" in poll
    assert "AbortController" in poll or "abort(" in poll
    assert "404" in poll
    assert "403" in poll or "permanent" in poll.lower() or "isPermanent" in poll
    assert "clearTimeout" in poll or "abort(" in poll
    assert 'status: "error"' in poll or "status: 'error'" in poll
    assert "我的文件" in src
    api_src = API_JS.read_text(encoding="utf-8")
    assert "...options" in api_src


def test_job_poll_uses_backoff_and_cancels_inflight_requests():
    src = APP_JSX.read_text(encoding="utf-8")
    poll = _job_poll_effect(src)
    assert "setTimeout" in poll
    assert "AbortController" in poll
    assert "signal" in poll
    lowered = poll.lower()
    assert "backoff" in lowered or "attempt" in lowered or "retry" in lowered or "2 **" in poll or "Math.min" in poll
    assert "max" in lowered or "limit" in lowered or ">=" in poll


def test_search_pager_uses_submitted_filter_snapshot():
    src = NDLTD_JSX.read_text(encoding="utf-8")
    assert "submitted" in src or "appliedFilters" in src or "resultFilters" in src
    pager = src[src.index("ndltd-pager") :]
    assert "runSearch(0)" not in pager
    assert "submitted" in pager or "appliedFilters" in pager or "resultFilters" in pager
    run = src[src.index("async function runSearch") : src.index("const total")]
    assert "submitted" in run or "filters" in run or "snapshot" in run


def test_topic_page_does_not_link_interactive_trend_to_itself(client, monkeypatch):
    from app.ndltd import pages as ndltd_pages

    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    ndltd_pages.clear_page_caches()
    html = client.get("/topics/yu-yan-mo-xing.html").text
    assert "在互動趨勢頁查看「語言模型」" not in html
    assert 'href="https://thesis.tmfdesk.com/topics/yu-yan-mo-xing.html">在互動趨勢頁' not in html
    assert "/trends/" not in html


def test_empty_and_incomplete_ndltd_databases_are_not_ready(client, tmp_path, monkeypatch):
    from app.ndltd.query import ndltd_index_ready

    empty = tmp_path / "empty.sqlite"
    empty.write_bytes(b"")
    monkeypatch.setenv("NDLTD_DB_PATH", str(empty))
    assert ndltd_index_ready() is False
    status = client.get("/api/ndltd/status")
    assert status.status_code == 200
    assert status.json().get("ready") is False
    schools = client.get("/api/ndltd/schools", params={"include_departments": False})
    assert schools.status_code == 503

    incomplete = tmp_path / "incomplete.sqlite"
    conn = sqlite3.connect(incomplete)
    conn.execute("CREATE TABLE leftover (id INTEGER)")
    conn.commit()
    conn.close()
    monkeypatch.setenv("NDLTD_DB_PATH", str(incomplete))
    assert ndltd_index_ready() is False
    assert client.get("/api/ndltd/status").json().get("ready") is False

    placeholder = tmp_path / "placeholder.sqlite"
    placeholder.write_bytes(b"sqlite-placeholder")
    monkeypatch.setenv("NDLTD_DB_PATH", str(placeholder))
    assert ndltd_index_ready() is False
    assert client.get("/api/ndltd/status").json().get("ready") is False

    partial = tmp_path / "partial-schema.sqlite"
    conn = sqlite3.connect(partial)
    conn.execute("CREATE TABLE theses(id)")
    conn.execute("CREATE TABLE thesis_advisors(thesis_id)")
    conn.execute("CREATE VIRTUAL TABLE theses_fts USING fts5(title_zh)")
    conn.commit()
    conn.close()
    monkeypatch.setenv("NDLTD_DB_PATH", str(partial))
    from app.ndltd import query as ndltd_query

    if hasattr(ndltd_query, "clear_ndltd_ready_cache"):
        ndltd_query.clear_ndltd_ready_cache()
    assert ndltd_query._validate_index_schema(partial) is False
    assert ndltd_index_ready() is False
    assert client.get("/api/ndltd/status").json().get("ready") is False
    schools = client.get("/api/ndltd/schools", params={"include_departments": False})
    assert schools.status_code == 503


def test_valid_ndltd_schema_is_ready_and_cached(client, tmp_path, monkeypatch):
    from app.ndltd import query as ndltd_query

    db_path = tmp_path / "thesis_index.sqlite"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE theses (
            id INTEGER PRIMARY KEY,
            title_zh TEXT NOT NULL DEFAULT '',
            title_en TEXT NOT NULL DEFAULT '',
            school TEXT NOT NULL,
            department TEXT NOT NULL,
            year INTEGER NOT NULL,
            degree TEXT NOT NULL DEFAULT '',
            author TEXT NOT NULL DEFAULT '',
            advisor TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            source_year INTEGER NOT NULL
        );
        CREATE TABLE thesis_advisors (
            thesis_id INTEGER NOT NULL,
            advisor TEXT NOT NULL,
            PRIMARY KEY (thesis_id, advisor)
        );
        CREATE VIRTUAL TABLE theses_fts USING fts5(
            title_zh, title_en, school, department, advisor, author,
            content='theses', content_rowid='id',
            tokenize='trigram'
        );
        """
    )
    conn.execute(
        "INSERT INTO theses VALUES (1,'測試題名','Test','國立臺灣大學','資訊工程學系',114,'碩士','王小明','林教授','https://hdl.handle.net/11296/aaa',114)"
    )
    conn.execute("INSERT INTO thesis_advisors VALUES (1,'林教授')")
    conn.execute("INSERT INTO theses_fts(theses_fts) VALUES ('rebuild')")
    conn.commit()
    conn.close()
    monkeypatch.setenv("NDLTD_DB_PATH", str(db_path))
    if hasattr(ndltd_query, "clear_ndltd_ready_cache"):
        ndltd_query.clear_ndltd_ready_cache()
    assert ndltd_query.ndltd_index_ready() is True
    status = client.get("/api/ndltd/status")
    assert status.json().get("ready") is True
    schools = client.get("/api/ndltd/schools", params={"include_departments": False})
    assert schools.status_code == 200
    assert ndltd_query.ndltd_index_ready() is True


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture()
def live_app_url(app):
    import uvicorn

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while time.time() < deadline:
        if server.started:
            break
        time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError("測試伺服器未能啟動")
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=8)


@pytest.fixture()
def member_login_upstream(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/_member/member.css":
            return httpx.Response(
                200,
                content=MEMBER_CSS.encode("utf-8"),
                headers={"content-type": "text/css; charset=utf-8"},
            )
        if request.url.path == "/_member/member.js":
            return httpx.Response(
                200,
                content=b"window.TMFMember={};",
                headers={"content-type": "application/javascript; charset=utf-8"},
            )
        if request.url.path.startswith("/member/"):
            return httpx.Response(
                200,
                content=LOGIN_HTML.encode("utf-8"),
                headers={"content-type": "text/html; charset=utf-8"},
            )
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(
        "app.member_proxy.create_member_client",
        lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            follow_redirects=False,
            timeout=httpx.Timeout(15.0, connect=5.0),
        ),
    )


def _measure(page, selector: str) -> tuple[float, float]:
    box = page.locator(selector).first.bounding_box()
    assert box is not None, selector
    return box["width"], box["height"]


def test_mobile_standalone_targets_are_at_least_44px(live_app_url, member_login_upstream, monkeypatch):
    from playwright.sync_api import sync_playwright

    from app.ndltd import pages as ndltd_pages

    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    ndltd_pages.clear_page_caches()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        try:
            page.goto(f"{live_app_url}/formats/", wait_until="networkidle")
            width, height = _measure(page, 'nav.bc a[href="/"]')
            assert width >= 44 and height >= 44, (width, height)

            page.goto(f"{live_app_url}/topics/", wait_until="networkidle")
            width, height = _measure(page, 'a[href="xin-ren.html"], a[href="/topics/xin-ren.html"]')
            assert width >= 44 and height >= 44, (width, height)

            page.goto(f"{live_app_url}/topics/yu-yan-mo-xing.html", wait_until="networkidle")
            assert page.locator("text=在互動趨勢頁查看").count() == 0

            page.goto(f"{live_app_url}/member/login", wait_until="networkidle")
            for selector in ("#tmf-account", "#tmf-password", ".tmf-m-toggle", ".tmf-m-foot a"):
                width, height = _measure(page, selector)
                assert width >= 44 and height >= 44, (selector, width, height)
        finally:
            browser.close()


def test_search_next_page_keeps_submitted_query(live_app_url):
    from playwright.sync_api import sync_playwright

    searches: list[str] = []

    def fulfill_search(route):
        searches.append(route.request.url)
        query = parse_qs(urlparse(route.request.url).query)
        offset = int((query.get("offset") or ["0"])[0])
        keyword = (query.get("q") or [""])[0]
        results = [
            {
                "id": offset + i + 1,
                "title_zh": f"{keyword}-{offset + i + 1}",
                "title_en": "",
                "school": "國立臺灣大學",
                "department": "資訊工程學系",
                "year": 114,
                "degree": "碩士",
                "advisor": "林教授",
                "url": "https://hdl.handle.net/11296/aaa",
            }
            for i in range(10)
        ]
        route.fulfill(
            status=200,
            content_type="application/json",
            body=__import__("json").dumps(
                {"total": 20, "total_capped": False, "limit": 10, "offset": offset, "results": results}
            ),
        )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/api/ndltd/status", lambda route: route.fulfill(status=200, content_type="application/json", body='{"ready": true}'))
        page.route(
            "**/api/ndltd/schools**",
            lambda route: route.fulfill(status=200, content_type="application/json", body='{"schools": []}'),
        )
        page.route("**/api/ndltd/search**", fulfill_search)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.locator("#ndltd-search input[placeholder='論文題目或研究主題']").fill("語言模型")
            page.locator("#ndltd-search button[type='submit']").click()
            page.locator(".ndltd-pager button", has_text="下一頁").wait_for()
            page.locator("#ndltd-search input[placeholder='論文題目或研究主題']").fill("深度學習")
            page.locator(".ndltd-pager button", has_text="下一頁").click()
            page.wait_for_timeout(400)
            assert len(searches) >= 2
            first = parse_qs(urlparse(searches[0]).query)
            second = parse_qs(urlparse(searches[1]).query)
            assert first.get("q") == ["語言模型"]
            assert first.get("offset") == ["0"]
            assert second.get("q") == ["語言模型"]
            assert second.get("offset") == ["10"]
        finally:
            browser.close()


def test_permanent_job_lookup_error_stops_polling(live_app_url):
    from playwright.sync_api import sync_playwright

    lookups = {"count": 0}

    def demo(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body='{"id":"job-missing-r4","status":"queued","orig_name":"demo.docx","findings":[]}',
        )

    def lookup(route):
        path = urlparse(route.request.url).path
        if path == "/api/jobs/job-missing-r4":
            lookups["count"] += 1
            route.fulfill(status=404, content_type="application/json", body='{"detail":"找不到文件"}')
            return
        route.fulfill(status=404, content_type="application/json", body='{"detail":"找不到文件"}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/api/jobs/demo", demo)
        page.route("**/api/jobs/job-missing-r4", lookup)
        page.route("**/api/jobs/job-missing-r4/**", lookup)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_role("button", name="用範例論文試玩（免上傳）").click()
            page.get_by_text("找不到文件").wait_for(timeout=5000)
            page.wait_for_timeout(2200)
            assert lookups["count"] == 1
            busy = page.locator(".banner-busy")
            assert busy.count() == 0 or not busy.first.is_visible()
            assert page.get_by_text("我的文件").count() >= 1
        finally:
            browser.close()
