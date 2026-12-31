from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app import events
from app.config import DB_PATH
from app.engine.profile import load_builtin
from app.format_pages import FORMAT_SCHOOLS, FORMAT_SLUGS
from app.main import app
from app.ndltd import pages as ndltd_pages
from app.school_preset import preset_spec_rows

ROOT = Path(__file__).resolve().parent.parent
REPO_PAGES = ROOT / "seo_pages"
ORIGIN = "https://thesis.tmfdesk.com"
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
SLUGS = [item[0] for item in FORMAT_SCHOOLS]


EXPECTED_SLUGS = [
    "ntu", "nthu", "nycu", "ncku", "nccu", "nchu",
    "nsysu", "ncu", "ccu", "ntnu", "ntust", "ntut",
]


@pytest.fixture()
def repo_pages(monkeypatch):
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    ndltd_pages.clear_page_caches()
    ndltd_pages.clear_sitemap_cache()
    yield
    ndltd_pages.clear_page_caches()
    ndltd_pages.clear_sitemap_cache()


@pytest.fixture()
def client(repo_pages):
    events.reset_event_rate()
    with TestClient(app) as c:
        yield c
    events.reset_event_rate()


def _json_ld(html: str) -> dict:
    match = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert match, "missing JSON-LD"
    return json.loads(match.group(1))


def _meta(html: str, attr: str, name: str) -> str | None:
    match = re.search(rf'<meta {attr}="{re.escape(name)}" content="([^"]*)"', html)
    return match.group(1) if match else None


def test_twelve_slugs_match_existing_presets():
    assert SLUGS == EXPECTED_SLUGS
    for slug, preset_id, _name, _sid in FORMAT_SCHOOLS:
        assert preset_id == f"{slug}-thesis"
        assert (ROOT / "profiles" / f"{preset_id}.json").is_file()


@pytest.mark.parametrize("slug", EXPECTED_SLUGS)
def test_format_landing_page_seo_and_rules(client, slug):
    school = next(item for item in FORMAT_SCHOOLS if item[0] == slug)
    _s, preset_id, school_name, school_sid = school
    profile = load_builtin(preset_id)

    resp = client.get(f"/formats/{slug}/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    html = resp.text
    canonical = f"{ORIGIN}/formats/{slug}/"

    title = re.search(r"<title>(.*?)</title>", html).group(1)
    assert title.startswith(f"{school_name}論文格式檢查")
    assert f'<link rel="canonical" href="{canonical}">' in html
    desc = _meta(html, "name", "description")
    assert desc and school_name in desc
    assert _meta(html, "property", "og:title") == title
    assert _meta(html, "property", "og:description") == desc
    assert _meta(html, "property", "og:url") == canonical
    assert _meta(html, "property", "og:type") == "website"
    assert _meta(html, "name", "twitter:card")
    assert _meta(html, "name", "twitter:title") == title
    assert _meta(html, "name", "twitter:description") == desc
    assert f"<h1>{school_name}論文格式檢查</h1>" in html

    ld = _json_ld(html)
    types = {node["@type"] for node in ld["@graph"]}
    assert {"BreadcrumbList", "WebPage", "FAQPage"} <= types
    webpage = next(node for node in ld["@graph"] if node["@type"] == "WebPage")
    assert webpage["url"] == canonical

    # 規格逐項等於 profiles/*.json 既有預設（不另外編造規則）。
    for key, label, value in preset_spec_rows(profile):
        row = re.search(
            rf'<tr data-spec="{key}"><th scope="row">(?:<svg\b.*?</svg>)?{re.escape(label)}</th><td>(.*?)</td></tr>',
            html,
            flags=re.S,
        )
        assert row, key
        assert row.group(1) == value.replace("&", "&amp;")
    if profile.get("description"):
        assert profile["description"] in html
    assert "參考預設" in html and "系所最新公告" in html

    # CTA 直接帶預選該校預設進入健檢。
    assert f'href="/?preset={preset_id}#upload"' in html
    assert html.count("data-track-cta=") == 2
    # 內部連結：其他 11 校、索引頁、既有學校資料庫頁。
    for other in EXPECTED_SLUGS:
        if other != slug:
            assert f'href="/formats/{other}/"' in html
    assert 'href="/formats/"' in html
    assert f'href="/schools/{school_sid}/"' in html
    assert client.get(f"/schools/{school_sid}/").status_code == 200

    head = client.head(f"/formats/{slug}/")
    assert head.status_code == 200


@pytest.mark.parametrize("slug", EXPECTED_SLUGS)
def test_format_landing_without_trailing_slash_redirects(client, slug):
    resp = client.get(f"/formats/{slug}", follow_redirects=False)
    assert resp.status_code == 301
    assert resp.headers["location"] == f"/formats/{slug}/"


def test_formats_index(client):
    resp = client.get("/formats/")
    assert resp.status_code == 200
    html = resp.text
    assert f'<link rel="canonical" href="{ORIGIN}/formats/">' in html
    for slug in EXPECTED_SLUGS:
        assert f'href="/formats/{slug}/"' in html
    ld = _json_ld(html)
    assert {node["@type"] for node in ld["@graph"]} >= {"BreadcrumbList", "CollectionPage"}
    redirect = client.get("/formats", follow_redirects=False)
    assert redirect.status_code == 301
    assert redirect.headers["location"] == "/formats/"


def test_unknown_format_slug_is_404(client):
    for path in ("/formats/unknown/", "/formats/unknown", "/formats/ntu/extra/", "/formats/NTU/"):
        assert client.get(path).status_code == 404, path


def test_sitemap_includes_format_pages_and_keeps_existing_urls(client):
    resp = client.get("/sitemap.xml")
    assert resp.status_code == 200
    locs = [n.text for n in ElementTree.fromstring(resp.content).findall("sm:url/sm:loc", NS)]
    for url in (
        f"{ORIGIN}/", f"{ORIGIN}/guide", f"{ORIGIN}/pricing", f"{ORIGIN}/oral",
        f"{ORIGIN}/schools/", f"{ORIGIN}/topics/",
    ):
        assert url in locs
    assert f"{ORIGIN}/formats/" in locs
    for slug in EXPECTED_SLUGS:
        assert f"{ORIGIN}/formats/{slug}/" in locs
    assert len(locs) == len(set(locs))


def test_existing_school_hash_pages_and_sitemap_intact(client):
    school_dirs = sorted(p.name for p in (REPO_PAGES / "schools").iterdir() if p.is_dir())
    assert len(school_dirs) == 143
    sitemap = client.get("/sitemap-schools.xml")
    assert sitemap.status_code == 200
    assert sitemap.content.replace(b"\r\n", b"\n") == (REPO_PAGES / "sitemap-schools.xml").read_bytes().replace(b"\r\n", b"\n")
    locs = [n.text for n in ElementTree.fromstring(sitemap.content).findall("sm:url/sm:loc", NS)]
    hash_locs = [loc for loc in locs if re.search(r"/schools/s-[0-9a-f]+/", loc or "")]
    files = list((REPO_PAGES / "schools").rglob("index.html"))
    assert len(hash_locs) == len(files)
    assert len(hash_locs) >= 343
    for sid in school_dirs:
        resp = client.get(f"/schools/{sid}/", follow_redirects=False)
        assert resp.status_code == 200, sid
        assert f'<link rel="canonical" href="{ORIGIN}/schools/{sid}/">' in resp.text
        bare = client.get(f"/schools/{sid}", follow_redirects=False)
        assert bare.status_code == 301
        assert bare.headers["location"] == f"/schools/{sid}/"


def test_school_pages_with_presets_link_to_format_pages(client):
    for slug, _pid, school_name, sid in FORMAT_SCHOOLS:
        html = client.get(f"/schools/{sid}/").text
        assert f'href="/formats/{slug}/"' in html, slug
        assert 'id="school-format-preset"' in html


def test_homepage_links_to_formats_index(client):
    if not (ROOT / "web" / "dist" / "index.html").exists():
        pytest.skip("frontend not built")
    assert client.get("/").status_code == 200
    bundles = list((ROOT / "web" / "dist" / "assets").glob("*.js"))
    js = "".join(b.read_text(encoding="utf-8") for b in bundles)
    assert 'href:"/formats/"' in js or '"/formats/"' in js
    assert "/formats/${" in js
    src = (ROOT / "web" / "src" / "App.jsx").read_text(encoding="utf-8")
    assert '<a href="/formats/">各校論文格式檢查</a>' in src


def test_school_page_files_not_modified():
    # 既有 /schools/s-* 靜態檔由 git 追蹤；本批不應改動任何 seo_pages 檔案。
    import subprocess

    out = subprocess.run(
        ["git", "diff", "--name-only", "29dcdd1c", "--", "seo_pages"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    if out.returncode == 0:
        assert out.stdout.strip() == ""


# ---------------------------------------------------------------- events

def _rows():
    conn = sqlite3.connect(DB_PATH)
    try:
        try:
            return conn.execute(
                "SELECT event_name, preset_id, format_slug, is_qa FROM site_events ORDER BY rowid"
            ).fetchall()
        except sqlite3.OperationalError:
            return []
    finally:
        conn.close()


def _post(client, payload, **kwargs):
    return client.post("/api/events", json=payload, **kwargs)


def test_event_allowlist_accepts_known_events(client):
    before = len(_rows())
    for name in sorted(events.EVENT_ALLOWLIST):
        resp = _post(client, {"event": name, "preset": "ntu-thesis", "slug": "ntu"})
        assert resp.status_code == 202, (name, resp.text)
    rows = _rows()[before:]
    assert [r[0] for r in rows] == sorted(events.EVENT_ALLOWLIST)
    assert all(r[3] == 0 for r in rows)


def test_event_rejects_unknown_event_and_fields(client):
    before = len(_rows())
    assert _post(client, {"event": "page_view"}).status_code == 400
    assert _post(client, {"event": "check_completed", "email": "a@example.com"}).status_code == 400
    assert _post(client, {"event": "check_completed", "filename": "my-thesis.docx"}).status_code == 400
    assert _post(client, {"event": "check_completed", "preset": "my-secret-profile"}).status_code == 400
    assert _post(client, {"event": "check_completed", "slug": "../etc"}).status_code == 400
    assert _post(client, {"event": "check_completed", "is_qa": "yes"}).status_code == 400
    assert _post(client, ["check_completed"]).status_code == 400
    assert _post(client, {"event": "x" * 100}).status_code == 400
    assert client.post("/api/events", content=b"not json", headers={"content-type": "application/json"}).status_code == 400
    assert client.post("/api/events", content=b"event=x", headers={"content-type": "text/plain"}).status_code == 400
    assert len(_rows()) == before


def test_event_body_size_cap(client):
    before = len(_rows())
    big = json.dumps({"event": "check_completed", "pad": "a" * 3000}).encode()
    resp = client.post("/api/events", content=big, headers={"content-type": "application/json"})
    assert resp.status_code == 413
    # 沒有 Content-Length 的串流請求也要受限。
    def gen():
        yield b'{"event": "check_completed", "pad": "'
        yield b"b" * 4096
        yield b'"}'
    resp = client.post("/api/events", content=gen(), headers={"content-type": "application/json"})
    assert resp.status_code == 413
    assert len(_rows()) == before
    assert events.MAX_EVENT_BYTES <= 4 * 1024


def test_event_qa_marking_and_filtering(client):
    base_real = events.event_counts(include_qa=False).get("result_png_downloaded", 0)
    base_all = events.event_counts(include_qa=True).get("result_png_downloaded", 0)
    assert _post(client, {"event": "result_png_downloaded"}).status_code == 202
    assert _post(client, {"event": "result_png_downloaded", "is_qa": True}).status_code == 202
    assert _post(client, {"event": "result_png_downloaded"}, headers={"X-Thesis-QA": "1"}).status_code == 202
    assert client.post("/api/events?qa=1", json={"event": "result_png_downloaded"}).status_code == 202
    assert events.event_counts(include_qa=False).get("result_png_downloaded", 0) == base_real + 1
    assert events.event_counts(include_qa=True).get("result_png_downloaded", 0) == base_all + 4


def test_event_table_stores_no_pii_columns(client):
    _post(client, {"event": "check_completed"})
    conn = sqlite3.connect(DB_PATH)
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(site_events)").fetchall()}
    finally:
        conn.close()
    assert cols == {"id", "event_name", "preset_id", "format_slug", "is_qa", "created_at"}


def test_event_rate_limit(client):
    events.reset_event_rate()
    statuses = [_post(client, {"event": "preset_selected"}).status_code for _ in range(events.EVENT_RATE_LIMIT + 1)]
    assert statuses[-1] == 429
    events.reset_event_rate()


def test_frontend_share_code_excludes_filename():
    src = (ROOT / "web" / "src" / "resultShare.js").read_text(encoding="utf-8")
    for forbidden in ("orig_name", "job.", "finding", "email", "paragraphs"):
        assert forbidden not in src, forbidden
    assert 'downloadBlob(blob, "thesis-format-check-result.png")' in (
        ROOT / "web" / "src" / "ResultSharePanel.jsx"
    ).read_text(encoding="utf-8")
    assert "thesis.tmfdesk.com" in src
