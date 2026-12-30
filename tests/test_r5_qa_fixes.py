from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_JSX = ROOT / "web" / "src" / "App.jsx"


def _source() -> str:
    return APP_JSX.read_text(encoding="utf-8")


def _function_body(src: str, name: str) -> str:
    for marker in (f"async function {name}(", f"function {name}("):
        start = src.find(marker)
        if start != -1:
            break
    else:
        raise AssertionError(f"找不到函式 {name}")
    brace = src.index("{", start)
    depth = 0
    for index, char in enumerate(src[brace:], brace):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return src[start : index + 1]
    raise AssertionError(f"函式 {name} 未正確結束")


def _job_poll_effect(src: str) -> str:
    start = src.index('if (!job || !["queued", "inspecting", "fixing"].includes(job.status)) return')
    end = src.index("}, [job]);", start)
    return src[start:end]


def test_open_job_discards_superseded_responses_before_commit():
    src = _source()
    body = _function_body(src, "openJob")
    assert "Seq" in body or "seq" in body or "generation" in body.lower()
    await_at = body.index("await api(")
    after_await = body[await_at:]
    commit_at = after_await.index("commitJob(")
    guard = after_await[:commit_at]
    assert "seq" in guard.lower() or "Seq" in guard or "generation" in guard.lower()
    assert "return" in guard
    click_sites = [line for line in src.splitlines() if "openJob(" in line and "onClick" in line]
    assert click_sites
    for line in click_sites:
        assert "openJob(j.id)" in line or "openJob(" in line


def test_open_job_handles_lookup_failure_and_refreshes_list():
    src = _source()
    body = _function_body(src, "openJob")
    assert "try" in body
    assert "catch" in body
    catch_at = body.index("catch")
    catch_body = body[catch_at:]
    assert "setError" in catch_body
    assert "refreshJobs" in catch_body
    assert "404" in catch_body or "permanent" in catch_body.lower() or "status" in catch_body
    boot = src[src.index('api("/api/session")') : src.index("useEffect(() => {\n    if (!boot)")]
    assert "openJob" in boot


def test_poll_errors_are_tracked_separately_and_cleared_on_recovery():
    src = _source()
    poll = _job_poll_effect(src)
    assert "setPollError" in poll or "pollError" in poll
    success_at = poll.index("attempt = 0")
    success_window = poll[success_at : success_at + 220]
    assert "setPollError" in success_window or 'setPollError("")' in poll or "setPollError('')" in poll
    catch_at = poll.index("catch")
    catch_body = poll[catch_at:]
    assert "setPollError" in catch_body
    transient = catch_body[catch_body.index("attempt += 1") :]
    assert "setError(e.message)" not in transient
    assert "banner-error" in src
    assert "pollError" in src
    assert "{error ?" not in src or "pollError" in src
    # 錯誤列已抽成共用 errorBanner；仍須把 pollError 顯示在原本的四個畫面。
    assert "error || pollError" in src or "pollError || error" in src
    shared_banner_sites = src.count("{errorBanner}")
    inline_error_banners = src.count("banner-error")
    assert shared_banner_sites >= 4 or inline_error_banners >= 4
    if shared_banner_sites:
        banner_at = src.index("const errorBanner =")
        banner_def = src[banner_at : banner_at + 280]
        assert "visibleError" in banner_def
        assert "banner-error" in banner_def
        assert "{visibleError}" in banner_def
    assert src.count("pollError") >= 2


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


def _job_payload(job_id: str, name: str, status: str = "ready") -> dict:
    return {
        "id": job_id,
        "status": status,
        "orig_name": name,
        "findings": [],
        "profile_id": "tw-thesis-default",
    }


def test_delayed_job_open_does_not_replace_newer_selection(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    jobs = {
        "jobs": [
            _job_payload("older", "older.docx"),
            _job_payload("newer", "newer.docx"),
        ]
    }

    def jobs_route(route):
        path = urlparse(route.request.url).path
        if path == "/api/jobs":
            route.fulfill(status=200, content_type="application/json", body=json.dumps(jobs))
            return
        if path == "/api/jobs/older":
            held.append(route)
            return
        if path == "/api/jobs/newer":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("newer", "newer.docx")),
            )
            return
        if path.endswith("/paragraphs"):
            route.fulfill(status=200, content_type="application/json", body='{"paragraphs":[]}')
            return
        route.fulfill(status=404, content_type="application/json", body='{"detail":"找不到文件"}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/api/jobs", jobs_route)
        page.route("**/api/jobs/**", jobs_route)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_text("我的文件").wait_for()
            page.get_by_role("button", name="older.docx").click()
            deadline = time.time() + 5
            while time.time() < deadline and not held:
                page.wait_for_timeout(50)
            assert held, "older 查詢應被攔截"
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("健檢完成 · newer.docx").wait_for(timeout=5000)
            held[0].fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("older", "older.docx")),
            )
            page.wait_for_timeout(500)
            assert page.get_by_text("健檢完成 · newer.docx").count() >= 1
            assert page.get_by_text("健檢完成 · older.docx").count() == 0
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
        finally:
            browser.close()


def test_expired_recent_document_shows_error_and_refreshes_list(live_app_url):
    from playwright.sync_api import sync_playwright

    listed = {"jobs": [_job_payload("qa", "qa.docx")]}
    lookups = {"count": 0}
    list_calls = {"count": 0}
    page_errors: list[str] = []

    def jobs_route(route):
        path = urlparse(route.request.url).path
        if path == "/api/jobs":
            list_calls["count"] += 1
            payload = listed if list_calls["count"] == 1 else {"jobs": []}
            route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))
            return
        if path == "/api/jobs/qa":
            lookups["count"] += 1
            route.fulfill(status=404, content_type="application/json", body='{"detail":"GoneQA"}')
            return
        route.fulfill(status=404, content_type="application/json", body='{"detail":"找不到文件"}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.route("**/api/jobs", jobs_route)
        page.route("**/api/jobs/**", jobs_route)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_role("button", name="qa.docx").click()
            page.get_by_text("GoneQA").wait_for(timeout=5000)
            banner = page.locator(".banner-error", has_text="GoneQA")
            assert banner.count() >= 1
            assert banner.first.is_visible()
            assert lookups["count"] >= 1
            assert page_errors == []
            assert list_calls["count"] >= 2
            assert page.get_by_role("button", name="qa.docx").count() == 0
        finally:
            browser.close()


def test_recovered_poll_error_clears_after_ready(live_app_url):
    from playwright.sync_api import sync_playwright

    lookups = {"count": 0}

    def demo(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(_job_payload("qa", "qa.docx", status="queued")),
        )

    def lookup(route):
        path = urlparse(route.request.url).path
        if path == "/api/jobs/demo":
            demo(route)
            return
        if path == "/api/jobs":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"jobs": [_job_payload("qa", "qa.docx", status="ready")]}),
            )
            return
        if path == "/api/jobs/qa":
            lookups["count"] += 1
            if lookups["count"] == 1:
                route.fulfill(status=503, content_type="application/json", body='{"detail":"TempQA"}')
                return
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("qa", "qa.docx", status="ready")),
            )
            return
        if path.endswith("/paragraphs"):
            route.fulfill(status=200, content_type="application/json", body='{"paragraphs":[]}')
            return
        route.continue_()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/api/jobs/demo", lookup)
        page.route("**/api/jobs", lookup)
        page.route("**/api/jobs/**", lookup)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_role("button", name="用範例論文試玩（免上傳）").click()
            page.get_by_text("TempQA").wait_for(timeout=5000)
            page.get_by_text("健檢完成 · qa.docx").wait_for(timeout=8000)
            page.wait_for_timeout(400)
            assert page.get_by_text("TempQA").count() == 0
            assert lookups["count"] >= 2
        finally:
            browser.close()
