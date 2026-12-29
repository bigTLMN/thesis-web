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


def test_run_unlock_fix_does_not_commit_after_selection_change():
    src = _source()
    body = _function_body(src, "runUnlockFix")
    load_at = body.index("await loadParagraphs(")
    after_load = body[load_at:]
    commit_at = after_load.index("commitJob(")
    guard = after_load[:commit_at]
    assert "jobIdRef" in guard
    assert "return" in guard
    download_at = after_load.find("await download(")
    if download_at != -1:
        before_download = after_load[:download_at]
        assert "jobIdRef" in before_download
        assert "return" in before_download


def test_remove_job_ignores_delete_failure_after_selection_change():
    src = _source()
    body = _function_body(src, "removeJob")
    catch_body = body[body.index("catch") :]
    set_error_at = catch_body.index("setError(")
    before_error = catch_body[:set_error_at]
    assert "jobIdRef" in before_error
    assert "return" in before_error


def test_download_fixed_ignores_failure_after_selection_change():
    src = _source()
    body = _function_body(src, "downloadFixed")
    await_at = body.index("await download(")
    catch_body = body[body.index("catch") :]
    assert "jobIdRef" in body[:await_at] or "requestJobId" in body[:await_at]
    hint_at = min(
        index
        for index in (catch_body.find("paymentHint("), catch_body.find("setError("))
        if index != -1
    )
    before_paint = catch_body[:hint_at]
    assert "jobIdRef" in before_paint
    assert "return" in before_paint


def test_doc_search_input_has_44px_hit_area_on_mobile():
    css = STYLES_CSS.read_text(encoding="utf-8")
    base_start = css.index(".doc-search-input {")
    base_block = css[base_start : css.index("}", base_start)].replace(" ", "")
    mobile_start = css.index("@media (max-width: 640px)")
    mobile_block = css[mobile_start:]
    mobile_has_rule = ".doc-search-input" in mobile_block
    mobile_ok = False
    if mobile_has_rule:
        rule_at = mobile_block.index(".doc-search-input")
        mobile_rule = mobile_block[rule_at : mobile_block.index("}", rule_at)].replace(" ", "")
        mobile_ok = "min-height:44px" in mobile_rule or "height:44px" in mobile_rule
    base_ok = ("min-height:44px" in base_block or "height:44px" in base_block) and "height:36px" not in base_block
    assert mobile_ok or base_ok, "行動版段落搜尋欄高度至少需 44px"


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
        "findings": [
            {
                "id": f"{job_id}-f1",
                "autofixable": True,
                "severity": "warn",
                "category": "punct",
                "message": "標點",
            }
        ],
        "profile_id": "tw-thesis-default",
        "preview": [{"index": 0, "text": preview_text, "chapter": "", "style": ""}],
    }


def _paragraphs_payload(text: str) -> str:
    return json.dumps(
        {
            "paragraphs": [
                {
                    "paragraph_index": 0,
                    "text": text,
                    "is_heading": False,
                    "can_apply": False,
                    "apply_block_reason": None,
                    "writable": False,
                    "write_note": None,
                    "chapter": "",
                    "style": "",
                }
            ]
        }
    )


def _wait_held(page, held: list, message: str) -> None:
    deadline = time.time() + 5
    while time.time() < deadline and not held:
        page.wait_for_timeout(50)
    assert held, message


def _fulfill_jobs_list(route, jobs: list) -> None:
    route.fulfill(
        status=200,
        content_type="application/json",
        body=json.dumps({"jobs": jobs}),
    )


def test_delayed_unlock_fix_does_not_restore_previous_document(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    unlock_started = {"value": False}

    def billing_route(route):
        path = urlparse(route.request.url).path
        if path == "/api/billing/entitlement":
            route.fulfill(
                status=200,
                content_type="application/json",
                body='{"can_download_fixed":true}',
            )
            return
        route.continue_()

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            _fulfill_jobs_list(
                route,
                [
                    _job_payload("older", "older.docx", "olderPREVIEW"),
                    _job_payload("newer", "newer.docx", "newerPREVIEW"),
                ],
            )
            return
        if path == "/api/jobs/older/unlock-fix" and method == "POST":
            unlock_started["value"] = True
            route.fulfill(status=200, content_type="application/json", body='{"status":"queued"}')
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
            if unlock_started["value"]:
                held.append(route)
                return
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("olderBODY"))
            return
        if path == "/api/jobs/newer/paragraphs":
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("newerBODY"))
            return
        route.fulfill(status=404, content_type="application/json", body='{"detail":"找不到文件"}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/api/billing/**", billing_route)
        page.route("**/api/jobs", jobs_route)
        page.route("**/api/jobs/**", jobs_route)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_text("我的文件").wait_for()
            page.get_by_role("button", name="older.docx").click()
            page.get_by_text("olderBODY").wait_for(timeout=5000)
            page.get_by_role("button", name="一鍵自動修復").click()
            _wait_held(page, held, "修復後的段落查詢應被攔截")
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            page.get_by_text("檔名：newer.docx").wait_for(timeout=5000)
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            held[0].fulfill(
                status=200,
                content_type="application/json",
                body=_paragraphs_payload("olderBODY"),
            )
            page.wait_for_timeout(800)
            assert page.get_by_text("檔名：newer.docx").count() >= 1
            assert page.get_by_text("檔名：older.docx").count() == 0
            assert page.get_by_text("newerBODY").count() >= 1
            assert page.get_by_text("olderBODY").count() == 0
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
        finally:
            browser.close()


def test_workspace_search_input_is_at_least_44px_on_mobile(live_app_url):
    from playwright.sync_api import sync_playwright

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            _fulfill_jobs_list(route, [_job_payload("older", "older.docx", "olderPREVIEW")])
            return
        if path == "/api/jobs/older" and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("older", "older.docx", "olderPREVIEW")),
            )
            return
        if path == "/api/jobs/older/paragraphs":
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("olderBODY"))
            return
        route.fulfill(status=404, content_type="application/json", body='{"detail":"找不到文件"}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.route("**/api/jobs", jobs_route)
        page.route("**/api/jobs/**", jobs_route)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_text("我的文件").wait_for()
            page.get_by_role("button", name="older.docx").click()
            page.get_by_role("button", name="內文").wait_for(timeout=5000)
            page.get_by_role("button", name="內文").click()
            page.get_by_text("olderBODY").wait_for(timeout=5000)
            search = page.locator("input.doc-search-input")
            search.wait_for(timeout=5000)
            box = search.bounding_box()
            assert box is not None
            assert box["height"] >= 44, box
        finally:
            browser.close()


def test_delayed_delete_failure_does_not_paint_error_on_new_document(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            _fulfill_jobs_list(
                route,
                [
                    _job_payload("older", "older.docx", "olderPREVIEW"),
                    _job_payload("newer", "newer.docx", "newerPREVIEW"),
                ],
            )
            return
        if path == "/api/jobs/older" and method == "DELETE":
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
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("olderBODY"))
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
            page.get_by_role("button", name="older.docx").click()
            page.get_by_text("olderBODY").wait_for(timeout=5000)
            page.get_by_role("button", name="刪除檔案").click()
            _wait_held(page, held, "刪除請求應被攔截")
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            page.get_by_text("檔名：newer.docx").wait_for(timeout=5000)
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            held[0].fulfill(
                status=500,
                content_type="application/json",
                body='{"detail":"DeleteQA"}',
            )
            page.wait_for_timeout(800)
            assert page.get_by_text("檔名：newer.docx").count() >= 1
            assert page.get_by_text("newerBODY").count() >= 1
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            assert page.get_by_text("DeleteQA").count() == 0
            assert page.get_by_text("無法刪除「older.docx」").count() == 0
        finally:
            browser.close()


def _download_jobs_route(held: list, download_status: int, download_body: str):
    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            _fulfill_jobs_list(
                route,
                [
                    _job_payload("older", "older.docx", "olderPREVIEW"),
                    _job_payload("newer", "newer.docx", "newerPREVIEW"),
                ],
            )
            return
        if path == "/api/jobs/older/download/fixed":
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
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("olderBODY"))
            return
        if path == "/api/jobs/newer/paragraphs":
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("newerBODY"))
            return
        route.fulfill(status=404, content_type="application/json", body='{"detail":"找不到文件"}')

    jobs_route.download_status = download_status
    jobs_route.download_body = download_body
    return jobs_route


def test_delayed_locked_download_failure_does_not_paint_error_on_new_document(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    jobs_route = _download_jobs_route(held, 402, '{"detail":"DownloadPayQA"}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/api/jobs", jobs_route)
        page.route("**/api/jobs/**", jobs_route)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_text("我的文件").wait_for()
            page.get_by_role("button", name="older.docx").click()
            page.get_by_text("olderBODY").wait_for(timeout=5000)
            page.get_by_role("button", name="下載 _fixed.docx（鎖定）").click()
            _wait_held(page, held, "下載請求應被攔截")
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            page.get_by_text("檔名：newer.docx").wait_for(timeout=5000)
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            held[0].fulfill(
                status=402,
                content_type="application/json",
                body='{"detail":"DownloadPayQA"}',
            )
            page.wait_for_timeout(800)
            assert page.get_by_text("檔名：newer.docx").count() >= 1
            assert page.get_by_text("newerBODY").count() >= 1
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            assert page.get_by_text("DownloadPayQA").count() == 0
            assert page.get_by_text("目前尚未開放付款").count() == 0
        finally:
            browser.close()


def test_delayed_unlocked_download_failure_does_not_paint_error_on_new_document(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    jobs_route = _download_jobs_route(held, 500, '{"detail":"DownloadQA"}')

    def billing_route(route):
        path = urlparse(route.request.url).path
        if path == "/api/billing/entitlement":
            route.fulfill(
                status=200,
                content_type="application/json",
                body='{"can_download_fixed":true}',
            )
            return
        route.continue_()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.route("**/api/billing/**", billing_route)
        page.route("**/api/jobs", jobs_route)
        page.route("**/api/jobs/**", jobs_route)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_text("我的文件").wait_for()
            page.get_by_role("button", name="older.docx").click()
            page.get_by_text("olderBODY").wait_for(timeout=5000)
            page.get_by_role("button", name="下載 _fixed.docx").click()
            _wait_held(page, held, "下載請求應被攔截")
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            page.get_by_text("檔名：newer.docx").wait_for(timeout=5000)
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            held[0].fulfill(
                status=500,
                content_type="application/json",
                body='{"detail":"DownloadQA"}',
            )
            page.wait_for_timeout(800)
            assert page.get_by_text("檔名：newer.docx").count() >= 1
            assert page.get_by_text("newerBODY").count() >= 1
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            assert page.get_by_text("下載失敗").count() == 0
            assert page.get_by_text("DownloadQA").count() == 0
        finally:
            browser.close()
