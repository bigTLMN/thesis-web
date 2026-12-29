from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_JSX = ROOT / "web" / "src" / "App.jsx"
NDLTD_JSX = ROOT / "web" / "src" / "NdltdSearchPanel.jsx"
STYLES = ROOT / "web" / "src" / "styles.css"
INDEX_HTML = ROOT / "web" / "index.html"
HTML_ACCEPT = {"Accept": "text/html"}
UNREADABLE_DOCX = "這個檔案不是可讀的 Word .docx，請重新匯出後再上傳。"
PUBLIC_HTML_CACHE = "public, max-age=60, s-maxage=300, stale-while-revalidate=60"


def test_ndltd_status_is_200_when_index_missing(client, monkeypatch):
    monkeypatch.setenv("NDLTD_DB_PATH", str(ROOT / "missing-ndltd-r2.sqlite"))
    status = client.get("/api/ndltd/status")
    assert status.status_code == 200
    payload = status.json()
    assert payload.get("ready") is False
    search = client.get("/api/ndltd/search", params={"q": "教育學"})
    assert search.status_code == 503
    schools = client.get("/api/ndltd/schools", params={"include_departments": False})
    assert schools.status_code == 503


def test_ndltd_status_ready_when_index_exists(client, tmp_path, monkeypatch):
    import sqlite3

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
    conn.commit()
    conn.close()
    monkeypatch.setenv("NDLTD_DB_PATH", str(db_path))
    status = client.get("/api/ndltd/status")
    assert status.status_code == 200
    assert status.json().get("ready") is True


def test_homepage_ndltd_panel_checks_status_before_schools_request():
    src = NDLTD_JSX.read_text(encoding="utf-8")
    assert "/api/ndltd/status" in src
    status_at = src.index("/api/ndltd/status")
    schools_at = src.index("/api/ndltd/schools?include_departments=false")
    assert status_at < schools_at
    assert "尚未就緒" in src
    assert "console.error" not in src


def test_frontend_rejects_uploads_over_25mb_before_request():
    src = APP_JSX.read_text(encoding="utf-8")
    upload = src[src.index("async function uploadFile(") : src.index("async function startDemo(")]
    assert "25" in upload
    assert "檔案超過 25MB 上限" in upload
    assert "file.size" in upload
    assert upload.index("file.size") < upload.index('api("/api/jobs"')


def test_backend_rejects_oversized_docx_with_413(client):
    from app.config import MAX_UPLOAD_BYTES

    payload = b"PK" + b"x" * (MAX_UPLOAD_BYTES + 10)
    resp = client.post(
        "/api/jobs",
        files={"file": ("too-big.docx", payload, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"profile_id": "tw-thesis-default"},
    )
    assert resp.status_code == 413
    assert "檔案超過 25MB 上限" in resp.text


def test_html_404_uses_site_chrome_and_large_home_link(client):
    missing = client.get("/this-page-does-not-exist-qa-r2", headers=HTML_ACCEPT)
    assert missing.status_code == 404
    html = missing.text
    assert "找不到頁面" in html
    assert "<header" in html
    assert "<footer" in html or "關於本站" in html
    assert 'href="/"' in html
    assert "回首頁" in html
    assert "min-height:44px" in html.replace(" ", "") or "min-height: 44px" in html
    cache = (missing.headers.get("cache-control") or "").lower()
    assert cache
    assert "no-store" in cache or "max-age=0" in cache


def test_mobile_primary_targets_meet_44px(client):
    css = STYLES.read_text(encoding="utf-8")
    compact = css.replace(" ", "")
    assert ".brand-home" in css
    assert "min-height:44px" in compact
    assert ".nav-toggle" in css
    assert ".btn-sm" in css
    seo = client.get("/schools/assets/style.css").text
    assert "min-height:44px" in seo.replace(" ", "") or "min-height: 44px" in seo
    about = client.get("/about").text
    assert "min-height: 44px" in about or "min-height:44px" in about
    missing = client.get("/this-page-does-not-exist-qa-r2", headers=HTML_ACCEPT).text
    assert "min-height: 44px" in missing or "min-height:44px" in missing


def test_unreadable_docx_uses_plain_language(client):
    fake = client.post(
        "/api/jobs",
        files={"file": ("fake.docx", b"this-is-not-a-word-file", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"profile_id": "tw-thesis-default"},
    )
    assert fake.status_code == 400
    assert fake.json()["detail"] == UNREADABLE_DOCX
    assert "ZIP" not in fake.json()["detail"]

    empty = client.post(
        "/api/jobs",
        files={"file": ("empty.docx", b"", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"profile_id": "tw-thesis-default"},
    )
    assert empty.status_code == 400
    assert empty.json()["detail"] == UNREADABLE_DOCX

    broken_zip = io.BytesIO()
    with zipfile.ZipFile(broken_zip, "w") as zf:
        zf.writestr("readme.txt", "not a thesis")
    broken = client.post(
        "/api/jobs",
        files={"file": ("broken.docx", broken_zip.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"profile_id": "tw-thesis-default"},
    )
    assert broken.status_code == 400
    assert broken.json()["detail"] == UNREADABLE_DOCX


def test_demo_start_uses_synchronous_lock():
    src = APP_JSX.read_text(encoding="utf-8")
    demo = src[src.index("async function startDemo(") : src.index("async function onUpload(")]
    assert "Ref" in demo or "Lock" in demo or "inFlight" in demo
    assert "busy || boot" in demo or "boot" in demo


def test_ranking_note_hides_min_formula(client):
    overview = client.get("/topics/").text
    assert "min(1" not in overview
    assert "min（1" not in overview
    assert "50" in overview
    assert "打折" in overview or "按比例" in overview
    detail = client.get("/topics/yu-yan-mo-xing.html").text
    assert "min(1" not in detail
    assert "打折" in detail or "按比例" in detail


def test_skip_to_main_content_link_exists():
    app_src = APP_JSX.read_text(encoding="utf-8")
    index = INDEX_HTML.read_text(encoding="utf-8")
    css = STYLES.read_text(encoding="utf-8")
    assert "跳至主要內容" in app_src
    assert "跳至主要內容" in index
    assert 'id="main-content"' in app_src or "id='main-content'" in app_src
    assert "skip-link" in app_src or "skip-to-main" in app_src
    assert "skip-link" in css or "skip-to-main" in css


def test_legal_pages_have_description_og_and_cache(client):
    for path, keyword in (("/about", "關於"), ("/privacy", "隱私"), ("/terms", "條款")):
        resp = client.get(path)
        assert resp.status_code == 200, path
        html = resp.text
        assert keyword in html
        assert re.search(r'<meta\s+name=["\']description["\']', html, re.I), path
        assert 'property="og:title"' in html or "property='og:title'" in html, path
        assert 'property="og:image"' in html or "property='og:image'" in html, path
        cache = resp.headers.get("cache-control") or ""
        assert cache, path
        assert "max-age" in cache or "no-store" in cache, path


def test_result_page_restores_last_job_after_reload():
    src = APP_JSX.read_text(encoding="utf-8")
    assert "sessionStorage" in src or "localStorage" in src
    assert "openJob" in src
    boot = src[src.index("api(\"/api/session\")") : src.index("useEffect(() => {\n    if (!boot)")]
    assert "openJob" in boot or "lastJob" in src or "LAST_JOB" in src
