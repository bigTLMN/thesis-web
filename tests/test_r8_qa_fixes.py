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
STYLES_CSS = ROOT / "web" / "src" / "styles.css"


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


def test_apply_collected_does_not_commit_after_selection_change():
    src = _source()
    body = _function_body(src, "applyCollected")
    assert "jobIdRef" in body
    first_await = body.index("await api(")
    after_first = body[first_await:]
    commit_at = after_first.index("commitJob(")
    guard = after_first[:commit_at]
    assert "jobIdRef" in guard
    assert "return" in guard
    second_await = after_first.index("await api(", 1)
    between = after_first[second_await:commit_at]
    assert "jobIdRef" in between
    download_at = body.index("await download(")
    before_download = body[commit_at:download_at]
    assert "jobIdRef" in before_download
    catch_body = body[body.index("catch") :]
    assert "jobIdRef" in catch_body
    assert "return" in catch_body


def test_guide_school_format_links_have_44px_hit_area():
    css = STYLES_CSS.read_text(encoding="utf-8")
    start = css.index(".landing-school-format-link")
    block = css[start : css.index("}", start)]
    compact = block.replace(" ", "")
    assert "min-height:44px" in compact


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


def _job_payload(job_id: str, name: str, preview_text: str, status: str = "ready") -> dict:
    return {
        "id": job_id,
        "status": status,
        "orig_name": name,
        "findings": [],
        "profile_id": "tw-thesis-default",
        "preview": [{"index": 0, "text": preview_text, "chapter": "", "style": ""}],
    }


def _paragraphs_payload(text: str, writable: bool = False) -> str:
    return json.dumps(
        {
            "paragraphs": [
                {
                    "paragraph_index": 0,
                    "text": text,
                    "is_heading": False,
                    "can_apply": writable,
                    "apply_block_reason": None,
                    "writable": writable,
                    "write_note": None,
                    "chapter": "",
                    "style": "",
                }
            ]
        }
    )


def _rewrite_payload(text: str) -> str:
    return json.dumps(
        {
            "rewrite_id": "rw-older",
            "paragraph_index": 0,
            "mode": "academic",
            "model": "qa",
            "original_text": text,
            "suggested_text": f"{text}-建議",
            "can_apply": True,
            "apply_block_reason": None,
        }
    )


def _wait_held(page, held: list, message: str) -> None:
    deadline = time.time() + 5
    while time.time() < deadline and not held:
        page.wait_for_timeout(50)
    assert held, message


def _queue_older_rewrite(page) -> None:
    page.get_by_role("button", name="older.docx").click()
    page.get_by_text("olderBODY").wait_for(timeout=5000)
    page.get_by_role("button", name="AI 學術潤稿").click()
    page.get_by_role("button", name="開始潤稿").click()
    page.get_by_role("button", name="加入寫回佇列").wait_for(timeout=5000)
    page.get_by_role("button", name="加入寫回佇列").click()
    page.get_by_role("button", name="批次寫回並下載 Word").wait_for(timeout=5000)


def test_delayed_apply_ai_does_not_restore_previous_document(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    downloads: list[str] = []

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            payload = {
                "jobs": [
                    _job_payload("older", "older.docx", "olderPREVIEW"),
                    _job_payload("newer", "newer.docx", "newerPREVIEW"),
                ]
            }
            route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))
            return
        if path == "/api/jobs/older/rewrite" and method == "POST":
            route.fulfill(status=200, content_type="application/json", body=_rewrite_payload("olderBODY"))
            return
        if path == "/api/jobs/older/apply-ai" and method == "POST":
            held.append(route)
            return
        if path == "/api/jobs/older/download/fixed":
            downloads.append(path)
            route.fulfill(status=200, content_type="application/octet-stream", body=b"PK")
            return
        if path == "/api/jobs/older" and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("older", "older.docx", "olderPREVIEW")),
            )
            return
        if path == "/api/jobs/newer" and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("newer", "newer.docx", "newerPREVIEW")),
            )
            return
        if path == "/api/jobs/older/paragraphs":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=_paragraphs_payload("olderBODY", writable=True),
            )
            return
        if path == "/api/jobs/newer/paragraphs":
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("newerBODY"))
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
            _queue_older_rewrite(page)
            page.get_by_role("button", name="批次寫回並下載 Word").click()
            _wait_held(page, held, "寫回請求應被攔截")
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            page.get_by_text("檔名：newer.docx").wait_for(timeout=5000)
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            held[0].fulfill(
                status=200,
                content_type="application/json",
                body='{"applied":1,"download_url":"/api/jobs/older/download/fixed","filename":"older_fixed.docx"}',
            )
            page.wait_for_timeout(800)
            assert page.get_by_text("檔名：newer.docx").count() >= 1
            assert page.get_by_text("檔名：older.docx").count() == 0
            assert page.get_by_text("newerBODY").count() >= 1
            assert page.get_by_text("olderBODY").count() == 0
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            assert page.get_by_text("已寫回 1 段，正在下載 Word").count() == 0
            assert downloads == []
        finally:
            browser.close()


def test_delayed_apply_ai_402_does_not_paint_error_on_new_document(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            payload = {
                "jobs": [
                    _job_payload("older", "older.docx", "olderPREVIEW"),
                    _job_payload("newer", "newer.docx", "newerPREVIEW"),
                ]
            }
            route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))
            return
        if path == "/api/jobs/older/rewrite" and method == "POST":
            route.fulfill(status=200, content_type="application/json", body=_rewrite_payload("olderBODY"))
            return
        if path == "/api/jobs/older/apply-ai" and method == "POST":
            held.append(route)
            return
        if path == "/api/jobs/older" and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("older", "older.docx", "olderPREVIEW")),
            )
            return
        if path == "/api/jobs/newer" and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("newer", "newer.docx", "newerPREVIEW")),
            )
            return
        if path == "/api/jobs/older/paragraphs":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=_paragraphs_payload("olderBODY", writable=True),
            )
            return
        if path == "/api/jobs/newer/paragraphs":
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("newerBODY"))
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
            _queue_older_rewrite(page)
            page.get_by_role("button", name="批次寫回並下載 Word").click()
            _wait_held(page, held, "寫回請求應被攔截")
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            page.get_by_text("檔名：newer.docx").wait_for(timeout=5000)
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            held[0].fulfill(
                status=402,
                content_type="application/json",
                body='{"detail":"ApplyPayQA"}',
            )
            page.wait_for_timeout(800)
            assert page.get_by_text("檔名：newer.docx").count() >= 1
            assert page.get_by_text("newerBODY").count() >= 1
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            assert page.get_by_text("ApplyPayQA").count() == 0
        finally:
            browser.close()


def test_guide_school_format_links_are_at_least_44px_on_mobile(live_app_url):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        try:
            page.goto(f"{live_app_url}/guide", wait_until="networkidle")
            page.get_by_role("heading", name="使用說明").wait_for(timeout=5000)
            links = page.locator("a.landing-school-format-link")
            count = links.count()
            assert count >= 1
            for index in range(count):
                box = links.nth(index).bounding_box()
                assert box is not None
                assert box["height"] >= 44, (index, box)
        finally:
            browser.close()
