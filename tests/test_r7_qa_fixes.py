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


def test_remove_job_clears_deleted_document_even_after_reselection():
    src = _source()
    body = _function_body(src, "removeJob")
    await_at = body.index("await api(")
    after_await = body[await_at:]
    reset_at = after_await.index("commitJob(null)")
    guard = after_await[:reset_at]
    assert "jobIdRef" in guard
    assert "deletedId" in guard
    # 刪除進行中若再次點選同一份文件，openJob 會推進 seq；
    # 不可只因 seq 改變就略過關閉仍在使用中的已刪文件。
    assert "seq !== jobOpenSeqRef.current" not in guard
    open_body = _function_body(src, "openJob")
    commit_at = open_body.index("commitJob(")
    before_commit = open_body[:commit_at]
    discarded = (
        "deletedJobIdsRef" in before_commit
        or "discardedJobIdsRef" in before_commit
        or "deletedIdsRef" in before_commit
    )
    assert discarded, "重新開啟已刪文件時不可把過期內容寫回工作區"


def test_run_inspect_does_not_commit_after_selection_change():
    src = _source()
    body = _function_body(src, "runInspect")
    assert "jobIdRef" in body or "targetJobId" in body
    await_at = body.index("await api(")
    after_await = body[await_at:]
    commit_at = after_await.index("commitJob(")
    guard = after_await[:commit_at]
    assert "jobIdRef" in guard
    assert "return" in guard
    catch_body = body[body.index("catch") :]
    assert "jobIdRef" in catch_body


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


def test_reselecting_document_during_deletion_clears_after_success(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    remaining = {"jobs": [_job_payload("older", "older.docx", "olderPREVIEW")]}

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            route.fulfill(status=200, content_type="application/json", body=json.dumps(remaining))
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
        if path == "/api/jobs/older/paragraphs":
            route.fulfill(status=200, content_type="application/json", body=_paragraphs_payload("olderBODY"))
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
            page.get_by_role("button", name="older.docx").click()
            page.get_by_text("olderBODY").wait_for(timeout=5000)
            page.get_by_text("健檢完成 · older.docx").wait_for(timeout=5000)
            remaining["jobs"] = []
            held[0].fulfill(status=200, content_type="application/json", body='{"ok":true}')
            page.get_by_role("button", name="用範例論文試玩（免上傳）").wait_for(timeout=5000)
            assert page.get_by_text("olderBODY").count() == 0
            assert page.get_by_text("健檢完成 · older.docx").count() == 0
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored in (None, "")
        finally:
            browser.close()


def test_failed_switch_during_deletion_still_clears_deleted_document(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    remaining = {
        "jobs": [
            _job_payload("older", "older.docx", "olderPREVIEW"),
            _job_payload("newer", "newer.docx", "newerPREVIEW"),
        ]
    }

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            route.fulfill(status=200, content_type="application/json", body=json.dumps(remaining))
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
            route.fulfill(status=404, content_type="application/json", body='{"detail":"GoneQA"}')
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
            page.get_by_text("GoneQA").wait_for(timeout=5000)
            remaining["jobs"] = [_job_payload("newer", "newer.docx", "newerPREVIEW")]
            held[0].fulfill(status=200, content_type="application/json", body='{"ok":true}')
            page.get_by_role("button", name="用範例論文試玩（免上傳）").wait_for(timeout=5000)
            assert page.get_by_text("olderBODY").count() == 0
            assert page.get_by_text("健檢完成 · older.docx").count() == 0
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored in (None, "")
        finally:
            browser.close()


def test_delayed_deletion_still_keeps_later_selection(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    remaining = {
        "jobs": [
            _job_payload("older", "older.docx", "olderPREVIEW"),
            _job_payload("newer", "newer.docx", "newerPREVIEW"),
        ]
    }

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            route.fulfill(status=200, content_type="application/json", body=json.dumps(remaining))
            return
        if path == "/api/jobs/newer" and method == "DELETE":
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
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            page.get_by_role("button", name="刪除檔案").click()
            _wait_held(page, held, "刪除請求應被攔截")
            page.get_by_role("button", name="older.docx").click()
            page.get_by_text("olderBODY").wait_for(timeout=5000)
            page.get_by_text("健檢完成 · older.docx").wait_for(timeout=5000)
            remaining["jobs"] = [_job_payload("older", "older.docx", "olderPREVIEW")]
            held[0].fulfill(status=200, content_type="application/json", body='{"ok":true}')
            page.wait_for_timeout(800)
            assert page.get_by_text("健檢完成 · older.docx").count() >= 1
            assert page.get_by_text("olderBODY").count() >= 1
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "older"
            assert page.get_by_role("button", name="用範例論文試玩（免上傳）").count() == 0
        finally:
            browser.close()


def test_delayed_inspect_does_not_restore_previous_document(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    older_status = {"value": "ready"}

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            payload = {
                "jobs": [
                    _job_payload("older", "older.docx", "olderPREVIEW", older_status["value"]),
                    _job_payload("newer", "newer.docx", "newerPREVIEW"),
                ]
            }
            route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))
            return
        if path == "/api/jobs/older/inspect" and method == "POST":
            held.append(route)
            return
        if path == "/api/jobs/older" and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(_job_payload("older", "older.docx", "olderPREVIEW", older_status["value"])),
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
            page.get_by_role("button", name="執行健檢").click()
            _wait_held(page, held, "健檢請求應被攔截")
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            page.get_by_text("檔名：newer.docx").wait_for(timeout=5000)
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            older_status["value"] = "queued"
            held[0].fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"id": "older", "status": "queued"}),
            )
            page.wait_for_timeout(400)
            assert page.get_by_text("檔名：newer.docx").count() >= 1
            assert page.get_by_text("檔名：older.docx").count() == 0
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            older_status["value"] = "ready"
            page.wait_for_timeout(1200)
            assert page.get_by_text("檔名：newer.docx").count() >= 1
            assert page.get_by_text("newerBODY").count() >= 1
            assert page.get_by_text("olderBODY").count() == 0
            assert page.get_by_text("olderPREVIEW").count() == 0
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
        finally:
            browser.close()
