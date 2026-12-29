from __future__ import annotations

import json
import socket
import sqlite3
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


def test_viewer_paragraphs_are_bound_to_the_active_job():
    src = _source()
    viewer = src[src.index("const viewerParagraphs") : src.index("const searchMatches")]
    assert "paragraphs.length" in viewer
    bound = (
        "paragraphsJobId" in viewer
        or "paragraphJobId" in viewer
        or "job?.id" in viewer
        or "job.id" in viewer
    )
    assert bound, "預覽段落必須綁定目前文件，避免切換後仍顯示上一份內文"
    open_body = _function_body(src, "openJob")
    commit_at = open_body.index("commitJob(")
    load_at = open_body.index("loadParagraphs(")
    between = open_body[commit_at:load_at]
    cleared = "setParagraphs([])" in between or "replaceParagraphs(" in between or "paragraphsJobId" in between
    associated = "paragraphsJobId" in src or "paragraphJobId" in src
    assert cleared or associated


def test_remove_job_only_resets_when_deleted_job_is_still_active():
    src = _source()
    body = _function_body(src, "removeJob")
    assert "try" in body
    assert "catch" in body
    catch_body = body[body.index("catch") :]
    assert "setError" in catch_body
    assert "orig_name" in body or "deletedName" in body or "檔名" in catch_body or "無法刪除" in catch_body
    await_at = body.index("await api(")
    after_await = body[await_at:]
    reset_at = after_await.index("commitJob(null)")
    guard = after_await[:reset_at]
    assert "jobIdRef" in guard or "deletedId" in guard
    assert "return" in guard or "!==" in guard or "===" in guard


def test_index_schema_requires_fts_match_query():
    from app.ndltd import query as ndltd_query

    src = Path(ndltd_query.__file__).read_text(encoding="utf-8")
    validate = src[src.index("def _validate_index_schema") : src.index("def ndltd_index_ready")]
    assert "MATCH" in validate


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


def test_switching_jobs_does_not_keep_previous_document_body(live_app_url):
    from playwright.sync_api import sync_playwright

    held: list = []
    jobs = {
        "jobs": [
            _job_payload("older", "older.docx", "olderPREVIEW"),
            _job_payload("newer", "newer.docx", "newerPREVIEW"),
        ]
    }

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            route.fulfill(status=200, content_type="application/json", body=json.dumps(jobs))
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
            held.append(route)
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
            page.get_by_role("button", name="newer.docx").click()
            page.get_by_text("健檢完成 · newer.docx").wait_for(timeout=5000)
            deadline = time.time() + 5
            while time.time() < deadline and not held:
                page.wait_for_timeout(50)
            assert held, "newer 段落查詢應被攔截"
            page.wait_for_timeout(1200)
            assert page.get_by_text("健檢完成 · newer.docx").count() >= 1
            assert page.get_by_text("olderBODY").count() == 0
            stored = page.evaluate("() => sessionStorage.getItem('thesis_last_job_id')")
            assert stored == "newer"
            held[0].fulfill(
                status=200,
                content_type="application/json",
                body=_paragraphs_payload("newerBODY"),
            )
            page.get_by_text("newerBODY").wait_for(timeout=5000)
            assert page.get_by_text("olderBODY").count() == 0
        finally:
            browser.close()


def test_delayed_deletion_does_not_close_later_selection(live_app_url):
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
            deadline = time.time() + 5
            while time.time() < deadline and not held:
                page.wait_for_timeout(50)
            assert held, "刪除請求應被攔截"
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


def test_failed_deletion_shows_error_and_keeps_document(live_app_url):
    from playwright.sync_api import sync_playwright

    deletes = {"count": 0}
    page_errors: list[str] = []
    jobs = {"jobs": [_job_payload("older", "older.docx", "olderPREVIEW")]}

    def jobs_route(route):
        path = urlparse(route.request.url).path
        method = route.request.method.upper()
        if path == "/api/jobs" and method == "GET":
            route.fulfill(status=200, content_type="application/json", body=json.dumps(jobs))
            return
        if path == "/api/jobs/older" and method == "DELETE":
            deletes["count"] += 1
            if deletes["count"] == 1:
                route.fulfill(status=503, content_type="application/json", body='{"detail":"DeleteQA"}')
                return
            route.fulfill(status=200, content_type="application/json", body='{"ok":true}')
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
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.route("**/api/jobs", jobs_route)
        page.route("**/api/jobs/**", jobs_route)
        try:
            page.goto(f"{live_app_url}/", wait_until="networkidle")
            page.get_by_role("button", name="older.docx").click()
            page.get_by_text("olderBODY").wait_for(timeout=5000)
            page.get_by_role("button", name="刪除檔案").click()
            page.get_by_text("DeleteQA").wait_for(timeout=5000)
            banner = page.locator(".banner-error", has_text="DeleteQA")
            assert banner.count() >= 1
            assert banner.first.is_visible()
            assert "older.docx" in banner.first.inner_text()
            assert page.get_by_text("健檢完成 · older.docx").count() >= 1
            assert page.get_by_text("olderBODY").count() >= 1
            assert page_errors == []
            jobs["jobs"] = []
            page.get_by_role("button", name="刪除檔案").click()
            deadline = time.time() + 5
            while time.time() < deadline and deletes["count"] < 2:
                page.wait_for_timeout(50)
            assert deletes["count"] >= 2
            page.get_by_role("button", name="用範例論文試玩（免上傳）").wait_for(timeout=5000)
        finally:
            browser.close()


def _ordinary_schema(conn: sqlite3.Connection) -> None:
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
            url TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE thesis_advisors (
            thesis_id INTEGER NOT NULL,
            advisor TEXT NOT NULL
        );
        CREATE TABLE theses_fts (
            title_zh TEXT,
            title_en TEXT,
            school TEXT,
            department TEXT,
            advisor TEXT,
            author TEXT
        );
        """
    )


def _fts_schema(conn: sqlite3.Connection) -> None:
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
            url TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE thesis_advisors (
            thesis_id INTEGER NOT NULL,
            advisor TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE theses_fts USING fts5(
            title_zh, title_en, school, department, advisor, author
        );
        """
    )


def test_ordinary_fts_table_is_not_ready_and_cannot_match(client, tmp_path, monkeypatch):
    from app.ndltd import query as ndltd_query

    ordinary = tmp_path / "ordinary-fts.sqlite"
    conn = sqlite3.connect(ordinary)
    _ordinary_schema(conn)
    conn.commit()
    conn.close()

    monkeypatch.setenv("NDLTD_DB_PATH", str(ordinary))
    if hasattr(ndltd_query, "clear_ndltd_ready_cache"):
        ndltd_query.clear_ndltd_ready_cache()

    probe = sqlite3.connect(ordinary)
    try:
        from_sql, where_sql, params, _mode = ndltd_query.build_search_sql("abc", None, None, None, None, None)
        with pytest.raises(sqlite3.OperationalError, match="theses_fts"):
            ndltd_query._capped_count(probe, from_sql, where_sql, params)
    finally:
        probe.close()

    assert ndltd_query._validate_index_schema(ordinary) is False
    assert ndltd_query.ndltd_index_ready() is False
    status = client.get("/api/ndltd/status")
    assert status.status_code == 200
    assert status.json().get("ready") is False

    valid = tmp_path / "fts-ready.sqlite"
    conn = sqlite3.connect(valid)
    _fts_schema(conn)
    conn.commit()
    conn.close()
    monkeypatch.setenv("NDLTD_DB_PATH", str(valid))
    if hasattr(ndltd_query, "clear_ndltd_ready_cache"):
        ndltd_query.clear_ndltd_ready_cache()
    probe = sqlite3.connect(valid)
    try:
        from_sql, where_sql, params, _mode = ndltd_query.build_search_sql("abc", None, None, None, None, None)
        counted = ndltd_query._capped_count(probe, from_sql, where_sql, params)
        assert counted == (0, False)
    finally:
        probe.close()
    assert ndltd_query._validate_index_schema(valid) is True
    assert ndltd_query.ndltd_index_ready() is True
