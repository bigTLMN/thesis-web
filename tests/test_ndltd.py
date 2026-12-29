from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree

import pytest

PIPELINE_PAGES = Path(
    os.environ.get("NDLTD_TEST_PAGES_DIR") or "/mnt/usb/tmp/ndltd-pipeline/seo_pages"
)
# 版本控制內的最小測試頁（101 個主題頁，含原本指向 /trends/ 的連結），
# 讓乾淨環境沒有 pipeline 產出時，頁面與內部連結測試仍可執行。
FIXTURE_PAGES = Path(__file__).resolve().parent / "fixtures" / "ndltd_seo_pages"
NTU_SID = "s-0ae53f54ab"
NTU_DID = "d-ae7e4d640e"
NCKU_SID = "s-3e8543a46f"
TOPIC_SLUG = "yu-yan-mo-xing"
_TOPIC_REDIRECT_TARGETS = {
    "sheng-cheng-shi": "sheng-cheng-shi-ren-gong-zhi-hui",
    "da-xing-yu-yan-mo-xing": "yu-yan-mo-xing",
    "gou-mai-yi-tu": "gou-mai-yi-yuan",
    "hu-li-ren-yuan": "hu-li",
    "tai-yang-neng-dian-chi": "tai-yang-neng",
}
_TOPIC_HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
_TOPIC_SLUG_RE = re.compile(
    r"(?:https://thesis\.tmfdesk\.com)?(?:/topics/)?([a-z0-9]+(?:-[a-z0-9]+)*)\.html",
    re.I,
)
_TOPIC_TITLES = {
    "yu-yan-mo-xing": "語言模型",
    "gou-mai-yi-yuan": "購買意願",
    "hu-li": "護理",
    "tai-yang-neng": "太陽能",
    "sheng-cheng-shi-ren-gong-zhi-hui": "生成式人工智慧",
}
REPO_TOPIC_PAGES = Path(__file__).resolve().parent.parent / "seo_pages" / "topics"


def _minimal_topic_html(slug: str) -> str:
    title = _TOPIC_TITLES.get(slug, slug)
    canonical = f"https://thesis.tmfdesk.com/topics/{slug}.html"
    return (
        '<html lang="zh-Hant"><head><meta charset="utf-8">'
        f"<title>{title} 主題</title><meta name=\"description\" content=\"{title} 主題說明\">"
        f'<link rel="canonical" href="{canonical}">'
        '<script type="application/ld+json">{"@context":"https://schema.org"}</script>'
        '</head><body><aside class="cta">免費論文格式健檢</aside>'
        "<p>政府資料開放授權條款第 1 版</p>"
        f"<h1>{title}</h1><a href=\"index.html\">主題總覽</a>"
        f'<a href="https://thesis.tmfdesk.com/trends/?topic={slug}">本主題趨勢</a>'
        "</body></html>"
    )


def _ensure_referenced_topic_pages(dest: Path) -> None:
    topics_dir = dest / "topics"
    topics_dir.mkdir(parents=True, exist_ok=True)
    needed = {TOPIC_SLUG}
    html_files = list(dest.rglob("*.html"))
    for path in html_files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for href in _TOPIC_HREF_RE.findall(text):
            match = _TOPIC_SLUG_RE.search(href)
            if not match:
                continue
            slug = match.group(1)
            if slug == "index":
                continue
            needed.add(_TOPIC_REDIRECT_TARGETS.get(slug, slug))
    for slug in needed:
        path = topics_dir / f"{slug}.html"
        if path.is_file():
            continue
        repo_src = REPO_TOPIC_PAGES / f"{slug}.html"
        if repo_src.is_file():
            shutil.copy2(repo_src, path)
            continue
        path.write_text(_minimal_topic_html(slug), encoding="utf-8")


def _normalize_copied_json_ld_closes(dest: Path) -> None:
    # 測試 fixture 會把 JSON-LD 結尾寫成 <\/script>；HTMLParser 不會把它當成結束標籤，
    # 後續注入的頁面 script 就會被誤併進 JSON-LD。複製後還原成真正的 </script>。
    for path in dest.rglob("*.html"):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        updated = text.replace("<\\/script>", "</script>")
        if updated != text:
            path.write_text(updated, encoding="utf-8")


def _copy_pages(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    source = PIPELINE_PAGES if PIPELINE_PAGES.is_dir() else FIXTURE_PAGES
    if source.is_dir():
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(source, dest)
        _ensure_referenced_topic_pages(dest)
        _normalize_copied_json_ld_closes(dest)
        return dest
    (dest / "assets").mkdir(exist_ok=True)
    (dest / "assets" / "style.css").write_text("body{color:#1d4e89}", encoding="utf-8")
    (dest / "index.html").write_text(
        "<html><head><title>總覽</title><meta name='description' content='總覽說明'>"
        "<link rel='canonical' href='https://thesis.tmfdesk.com/schools/'>"
        "<link rel='stylesheet' href='assets/style.css'>"
        "<script type='application/ld+json'>{}</script></head>"
        "<body><aside class='cta'>免費論文格式健檢</aside>"
        "<p>政府資料開放授權條款第 1 版</p></body></html>",
        encoding="utf-8",
    )
    (dest / "topics").mkdir(exist_ok=True)
    (dest / "topics" / "index.html").write_text(
        '<html><head><title>研究主題總覽</title><meta name="description" content="研究主題總覽說明">'
        '<link rel="canonical" href="https://thesis.tmfdesk.com/topics/">'
        '<script type="application/ld+json">{}</script></head>'
        '<body><aside class="cta">免費論文格式健檢</aside>'
        "<p>政府資料開放授權條款第 1 版</p><h1>研究主題</h1>"
        f'<a href="{TOPIC_SLUG}.html">語言模型</a></body></html>',
        encoding="utf-8",
    )
    _ensure_referenced_topic_pages(dest)
    return dest


def _build_fixture_db(path: Path) -> None:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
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
    rows = [
        (1, "大型語言模型於學術寫作之應用", "LLM for academic writing", "國立臺灣大學", "資訊管理學系", 114, "碩士", "王小明", "林教授", "https://hdl.handle.net/11296/aaa", 114),
        (2, "校園網路安全防護研究", "Campus network security", "國立臺灣大學", "資訊工程學系", 113, "碩士", "陳小華", "林教授", "https://hdl.handle.net/11296/bbb", 113),
        (3, "電動車電池熱管理", "EV battery thermal", "國立成功大學", "機械工程學系", 112, "博士", "李大偉", "張教授", "https://hdl.handle.net/11296/ccc", 112),
        (4, "深度學習影像辨識", "Deep learning vision", "國立臺灣大學", "資訊管理學系", 112, "碩士", "周小美", "林教授; 吳教授", "https://hdl.handle.net/11296/ddd", 112),
    ]
    conn.executemany("INSERT INTO theses VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.executemany(
        "INSERT INTO thesis_advisors VALUES (?,?)",
        [(1, "林教授"), (2, "林教授"), (3, "張教授"), (4, "林教授"), (4, "吳教授")],
    )
    conn.execute("INSERT INTO theses_fts(theses_fts) VALUES ('rebuild')")
    conn.commit()
    conn.close()


@pytest.fixture()
def ndltd_pages(tmp_path_factory, monkeypatch):
    from tests.conftest import TEST_DATA

    pages = TEST_DATA / "seo_pages"
    _copy_pages(pages)
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(pages))
    monkeypatch.setenv("NDLTD_DATA_DIR", str(TEST_DATA / "ndltd-data"))
    return pages


@pytest.fixture()
def ndltd_db(ndltd_pages, monkeypatch):
    from tests.conftest import TEST_DATA

    db_path = TEST_DATA / "thesis_index.sqlite"
    _build_fixture_db(db_path)
    monkeypatch.setenv("NDLTD_DB_PATH", str(db_path))
    return db_path


def test_schools_overview_ok(client, ndltd_pages):
    resp = client.get("/schools/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "全臺" in resp.text or "總覽" in resp.text
    assert 'rel="canonical"' in resp.text or "rel='canonical'" in resp.text
    assert "application/ld+json" in resp.text
    assert "格式健檢" in resp.text
    assert "政府資料開放授權條款" in resp.text
    assert "/schools/assets/style.css" in resp.text
    head = client.head("/schools/")
    assert head.status_code == 200


def test_schools_redirect(client, ndltd_pages):
    resp = client.get("/schools", follow_redirects=False)
    assert resp.status_code == 301
    assert resp.headers["location"].endswith("/schools/")


def test_school_and_department_pages(client, ndltd_pages):
    school = client.get(f"/schools/{NTU_SID}/")
    assert school.status_code == 200
    assert "國立臺灣大學" in school.text
    assert 'name="description"' in school.text
    assert f"https://thesis.tmfdesk.com/schools/{NTU_SID}/" in school.text
    assert "application/ld+json" in school.text
    assert "/schools/assets/style.css" in school.text
    assert "../../assets/style.css" not in school.text
    assert "格式健檢" in school.text

    ncku = client.get(f"/schools/{NCKU_SID}/")
    assert ncku.status_code == 200
    assert "國立成功大學" in ncku.text
    assert 'name="description"' in ncku.text

    dept = client.get(f"/schools/{NTU_SID}/{NTU_DID}/")
    assert dept.status_code == 200
    assert "資訊管理學系" in dept.text
    assert f"https://thesis.tmfdesk.com/schools/{NTU_SID}/{NTU_DID}/" in dept.text
    assert "application/ld+json" in dept.text
    assert "../../../assets/style.css" not in dept.text
    assert "/schools/assets/style.css" in dept.text


def test_topics_pages(client, ndltd_pages):
    index = client.get("/topics/")
    assert index.status_code == 200
    assert "主題" in index.text or "研究" in index.text
    topic = client.get(f"/topics/{TOPIC_SLUG}.html")
    assert topic.status_code == 200
    assert "語言模型" in topic.text or TOPIC_SLUG in topic.text
    assert "application/ld+json" in topic.text
    assert 'rel="canonical"' in topic.text


def test_copy_pages_fallback_creates_canonical_topic_html(tmp_path, monkeypatch):
    monkeypatch.setattr("tests.test_ndltd.PIPELINE_PAGES", tmp_path / "missing-pipeline-pages")
    dest = tmp_path / "seo_pages"
    copied = _copy_pages(dest)
    topic = copied / "topics" / f"{TOPIC_SLUG}.html"
    assert topic.is_file()
    html = topic.read_text(encoding="utf-8")
    assert "語言模型" in html or TOPIC_SLUG in html
    assert f"https://thesis.tmfdesk.com/topics/{TOPIC_SLUG}.html" in html
    referenced = set()
    href_re = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
    slug_re = re.compile(
        r"(?:https://thesis\.tmfdesk\.com)?(?:/topics/)?([a-z0-9]+(?:-[a-z0-9]+)*)\.html",
        re.I,
    )
    redirects = {
        "sheng-cheng-shi": "sheng-cheng-shi-ren-gong-zhi-hui",
        "da-xing-yu-yan-mo-xing": "yu-yan-mo-xing",
        "gou-mai-yi-tu": "gou-mai-yi-yuan",
        "hu-li-ren-yuan": "hu-li",
        "tai-yang-neng-dian-chi": "tai-yang-neng",
    }
    for path in copied.rglob("*.html"):
        for href in href_re.findall(path.read_text(encoding="utf-8")):
            match = slug_re.search(href)
            if not match:
                continue
            slug = match.group(1)
            if slug == "index":
                continue
            referenced.add(redirects.get(slug, slug))
    referenced.add(TOPIC_SLUG)
    missing = [
        slug
        for slug in sorted(referenced)
        if not (copied / "topics" / f"{slug}.html").is_file()
    ]
    assert missing == []


def test_css_served_without_clobbering_vite_assets(client, ndltd_pages):
    css = client.get("/schools/assets/style.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]
    assert "--brand" in css.text or "body" in css.text
    missing_vite = client.get("/assets/style.css")
    assert missing_vite.status_code == 404


def test_missing_ndltd_pages_are_http_404(client, ndltd_pages):
    missing_school = client.get("/schools/not-a-real-school")
    assert missing_school.status_code == 404
    assert "找不到" in missing_school.text
    home = client.get("/")
    assert missing_school.text != home.text

    missing_dept = client.get(f"/schools/{NTU_SID}/d-ffffffffffffffff/")
    assert missing_dept.status_code == 404

    missing_topic = client.get("/topics/not-a-real-topic.html")
    assert missing_topic.status_code == 404

    unknown = client.get("/schools/s-ffffffffffff/")
    assert unknown.status_code == 404


def test_path_traversal_rejected(client, ndltd_pages):
    paths = [
        "/schools/s-0ae53f54ab/../../../app/main.py",
        "/schools/%2e%2e/%2e%2e/app/config.py",
        "/topics/../../app/seo.py",
        "/schools/assets/../../../app/main.py",
        "/schools/s-0ae53f54ab/d-ae7e4d640e/../../../../etc/passwd",
    ]
    for path in paths:
        resp = client.get(path)
        assert resp.status_code in {404, 400, 301, 307, 422}, path
        assert "FastAPI" not in resp.text
        assert "SECRET" not in resp.text
        assert "root:" not in resp.text
        assert "def spa_index" not in resp.text


def test_sitemaps_are_valid_and_include_school_pages(client, ndltd_pages):
    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Sitemap: https://thesis.tmfdesk.com/sitemap.xml" in robots.text
    assert "Sitemap: https://thesis.tmfdesk.com/sitemap-ndltd-index.xml" in robots.text

    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    root = ElementTree.fromstring(sitemap.content)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [node.text for node in root.findall("sm:url/sm:loc", ns)]
    assert "https://thesis.tmfdesk.com/" in locs

    schools = client.get("/sitemap-schools.xml")
    assert schools.status_code == 200
    school_root = ElementTree.fromstring(schools.content)
    school_locs = [node.text for node in school_root.findall("sm:url/sm:loc", ns)]
    assert "https://thesis.tmfdesk.com/schools/" in school_locs
    assert any("/schools/s-" in (loc or "") for loc in school_locs)
    assert len(school_locs) >= 2

    topics = client.get("/sitemap-topics.xml")
    assert topics.status_code == 200
    topic_root = ElementTree.fromstring(topics.content)
    topic_locs = [node.text for node in topic_root.findall("sm:url/sm:loc", ns)]
    assert any("/topics/" in (loc or "") for loc in topic_locs)

    index = client.get("/sitemap-ndltd-index.xml")
    assert index.status_code == 200
    index_root = ElementTree.fromstring(index.content)
    index_locs = [node.text for node in index_root.findall("sm:sitemap/sm:loc", ns)]
    assert "https://thesis.tmfdesk.com/sitemap-schools.xml" in index_locs
    assert "https://thesis.tmfdesk.com/sitemap-topics.xml" in index_locs


def test_search_by_advisor_keyword_school_and_pagination(client, ndltd_db):
    by_advisor = client.get("/api/ndltd/search", params={"advisor": "林教授", "limit": 2, "offset": 0})
    assert by_advisor.status_code == 200, by_advisor.text
    payload = by_advisor.json()
    assert payload["total"] == 3
    assert payload["limit"] == 2
    assert len(payload["results"]) == 2
    assert all(item["advisor"] for item in payload["results"])

    page2 = client.get("/api/ndltd/search", params={"advisor": "林教授", "limit": 2, "offset": 2})
    assert page2.status_code == 200
    assert len(page2.json()["results"]) == 1

    by_q = client.get("/api/ndltd/search", params={"q": "大型語言"})
    assert by_q.status_code == 200
    titles = [item["title_zh"] for item in by_q.json()["results"]]
    assert any("大型語言模型" in title for title in titles)

    filtered = client.get(
        "/api/ndltd/search",
        params={"school": "國立臺灣大學", "department": "資訊管理學系", "year": 114, "degree": "碩士"},
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["results"][0]["title_zh"].startswith("大型語言模型")

    empty = client.get("/api/ndltd/search")
    assert empty.status_code == 400

    schools = client.get("/api/ndltd/schools", params={"include_departments": False})
    assert schools.status_code == 200
    assert schools.json()["total_schools"] == 2


def test_search_sql_injection_is_safe(client, ndltd_db):
    payloads = [
        {"q": "'; DROP TABLE theses; --"},
        {"advisor": "林教授' OR '1'='1"},
        {"school": "國立臺灣大學'; DELETE FROM theses; --"},
        {"q": '" OR 1=1 --'},
    ]
    for params in payloads:
        resp = client.get("/api/ndltd/search", params=params)
        assert resp.status_code in {200, 400, 422}, resp.text
        if resp.status_code == 200:
            assert "results" in resp.json()
    still = client.get("/api/ndltd/search", params={"advisor": "林教授"})
    assert still.status_code == 200
    assert still.json()["total"] == 3


def test_search_rejects_overlong_params(client, ndltd_db):
    too_long = "測" * 101
    resp = client.get("/api/ndltd/search", params={"q": too_long})
    assert resp.status_code == 422
    resp2 = client.get("/api/ndltd/search", params={"advisor": too_long})
    assert resp2.status_code == 422
    resp3 = client.get("/api/ndltd/search", params={"q": "論文", "limit": 101})
    assert resp3.status_code == 422


def test_search_missing_db_returns_503(client, ndltd_pages, monkeypatch):
    monkeypatch.setenv("NDLTD_DB_PATH", "/mnt/usb/tmp/thesis-monetization-pytest/missing-ndltd.sqlite")
    resp = client.get("/api/ndltd/search", params={"q": "論文題目"})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "索引" in detail or "資料庫" in detail
    home = client.get("/")
    assert home.status_code == 200
    health = client.get("/healthz")
    assert health.status_code == 200


def test_phase1_unknown_path_still_404(client, ndltd_pages):
    spa = client.get("/this-path-does-not-exist")
    assert spa.status_code == 404
    api_missing = client.get("/api/does-not-exist")
    assert api_missing.status_code == 404


def test_slashless_missing_school_or_department_is_404(client, ndltd_pages):
    missing_school = client.get("/schools/s-0000000000", follow_redirects=False)
    assert missing_school.status_code == 404
    assert "找不到" in missing_school.text

    missing_dept = client.get(f"/schools/{NTU_SID}/d-0000000000", follow_redirects=False)
    assert missing_dept.status_code == 404
    assert "找不到" in missing_dept.text

    existing_school = client.get(f"/schools/{NTU_SID}", follow_redirects=False)
    assert existing_school.status_code == 301
    assert existing_school.headers["location"].endswith(f"/schools/{NTU_SID}/")

    existing_dept = client.get(f"/schools/{NTU_SID}/{NTU_DID}", follow_redirects=False)
    assert existing_dept.status_code == 301
    assert existing_dept.headers["location"].endswith(f"/schools/{NTU_SID}/{NTU_DID}/")


def test_ndltd_rate_limit_is_30_per_minute(client, ndltd_db):
    codes = []
    last = None
    for _ in range(31):
        last = client.get("/api/ndltd/search", params={"advisor": "林教授"})
        codes.append(last.status_code)
    assert codes[:30] == [200] * 30
    assert codes[30] == 429
    detail = last.json()["detail"]
    assert "查詢" in detail
    assert "稍後" in detail


def test_short_keyword_requires_school_department_or_advisor(client, ndltd_db):
    bare = client.get("/api/ndltd/search", params={"q": "論"})
    assert bare.status_code == 400
    detail = bare.json()["detail"]
    assert "學校" in detail or "系所" in detail or "指導教授" in detail

    two_chars = client.get("/api/ndltd/search", params={"q": "AI"})
    assert two_chars.status_code == 400

    with_school = client.get("/api/ndltd/search", params={"q": "論", "school": "國立臺灣大學"})
    assert with_school.status_code == 200
    assert with_school.json()["mode"] == "like_short_query"

    with_advisor = client.get("/api/ndltd/search", params={"q": "論", "advisor": "林教授"})
    assert with_advisor.status_code == 200


def test_search_count_is_capped(client, ndltd_db, monkeypatch):
    monkeypatch.setattr("app.ndltd.query.SEARCH_COUNT_CAP", 2)
    resp = client.get("/api/ndltd/search", params={"advisor": "林教授"})
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["total"] == 2
    assert payload["total_capped"] is True
    assert len(payload["results"]) == 3


def test_ndltd_concurrency_limit_returns_503(client, ndltd_db, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from app.ndltd import query as query_mod

    entered = threading.Semaphore(0)
    release = threading.Event()
    original = query_mod.connect_ro

    def blocked_connect(path=None):
        entered.release()
        if not release.wait(timeout=8):
            raise RuntimeError("concurrency test timed out")
        return original(path)

    monkeypatch.setattr(query_mod, "connect_ro", blocked_connect)

    def hit():
        return client.get("/api/ndltd/search", params={"advisor": "林教授"})

    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [pool.submit(hit) for _ in range(4)]
            for _ in range(4):
                assert entered.acquire(timeout=3)
            busy = hit()
            release.set()
            results = [fut.result(timeout=5) for fut in futs]
    finally:
        release.set()

    assert busy.status_code == 503
    assert "查詢" in busy.json()["detail"]
    assert all(item.status_code == 200 for item in results)


SITE_HOSTS = {"thesis.tmfdesk.com", "testserver", "localhost", "127.0.0.1"}
HREF_RE = re.compile(r"""href\s*=\s*(["'])(.*?)\1""", re.I | re.S)


class _HrefParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name == "href" and value:
                self.hrefs.append(value)


def _page_url_for_file(rel: Path) -> str:
    posix = rel.as_posix()
    if posix == "index.html":
        return "/schools/"
    if posix == "topics/index.html":
        return "/topics/"
    if posix.startswith("topics/") and posix.endswith(".html"):
        return "/" + posix
    if posix.startswith("schools/") and posix.endswith("/index.html"):
        return "/" + posix[: -len("index.html")]
    return "/" + posix


def _internal_path(href: str, page_url: str) -> str | None:
    raw = href.strip()
    if not raw or raw.startswith(("#", "mailto:", "javascript:", "tel:")):
        return None
    joined = urljoin("http://testserver" + page_url, raw)
    parsed = urlparse(joined)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        host = parsed.netloc.split("@")[-1].split(":")[0].lower()
        if host not in SITE_HOSTS:
            return None
    path = parsed.path or "/"
    if parsed.query:
        return path + "?" + parsed.query
    return path


def test_served_ndltd_pages_have_no_broken_internal_hrefs(client, ndltd_pages):
    html_files = sorted(ndltd_pages.rglob("*.html"))
    assert html_files, "缺少 NDLTD 靜態頁"
    topic_html = list((ndltd_pages / "topics").glob("*.html"))
    assert len(topic_html) >= 101

    requested: set[str] = set()
    trends_hrefs: list[str] = []
    missing: list[str] = []

    scan_files = [
        ndltd_pages / "index.html",
        *sorted((ndltd_pages / "topics").glob("*.html")),
        *sorted((ndltd_pages / "schools").rglob("index.html")),
    ]
    for path in scan_files:
        page_url = _page_url_for_file(path.relative_to(ndltd_pages))
        resp = client.get(page_url)
        assert resp.status_code == 200, f"{page_url} -> {resp.status_code}"
        parser = _HrefParser()
        parser.feed(resp.text)
        hrefs = parser.hrefs or HREF_RE.findall(resp.text)
        if hrefs and isinstance(hrefs[0], tuple):
            hrefs = [item[1] for item in hrefs]
        for href in hrefs:
            if "/trends" in href:
                trends_hrefs.append(f"{page_url} -> {href}")
            internal = _internal_path(href, page_url)
            if internal is None or internal in requested:
                continue
            requested.add(internal)
            target = client.get(internal, follow_redirects=True)
            if target.status_code == 404:
                missing.append(f"{page_url} -> {href} ({internal})")

    assert not trends_hrefs, "仍有 href 指向 /trends：\n" + "\n".join(trends_hrefs[:20])
    assert not missing, "站內連結 404：\n" + "\n".join(missing[:20])


def test_topic_trends_links_are_rewritten_to_topic_pages(client, ndltd_pages):
    topic = client.get(f"/topics/{TOPIC_SLUG}.html")
    assert topic.status_code == 200
    assert "/trends" not in topic.text
    assert f"/topics/{TOPIC_SLUG}.html" in topic.text or f"https://thesis.tmfdesk.com/topics/{TOPIC_SLUG}.html" in topic.text
    assert 'href="/topics/"' in topic.text or 'href="https://thesis.tmfdesk.com/topics/"' in topic.text

    index = client.get("/topics/")
    assert index.status_code == 200
    assert "/trends" not in index.text
    assert "/topics/" in index.text


def test_topics_index_html_redirects_to_topics_slash(client, ndltd_pages):
    resp = client.get("/topics/index.html", follow_redirects=False)
    assert resp.status_code == 301
    assert resp.headers["location"].endswith("/topics/")
    head = client.head("/topics/index.html", follow_redirects=False)
    assert head.status_code == 301
    assert head.headers["location"].endswith("/topics/")


def test_ndltd_default_paths_use_persistent_dir(monkeypatch):
    for key in ("NDLTD_DATA_DIR", "NDLTD_PAGES_DIR", "NDLTD_DB_PATH", "NDLTD_TRENDS_CACHE"):
        monkeypatch.delenv(key, raising=False)
    from app.ndltd.pages import default_data_dir, pages_root
    from app.ndltd.query import resolve_db_path, resolve_trends_cache

    repo_pages = Path(__file__).resolve().parents[1] / "seo_pages"
    assert default_data_dir() == Path("/mnt/usb/thesis-ndltd/data")
    persistent = Path("/mnt/usb/thesis-ndltd/data/seo_pages")
    assert pages_root() == (persistent if persistent.is_dir() else repo_pages.resolve())
    assert resolve_db_path() == Path("/mnt/usb/thesis-ndltd/data/thesis_index.sqlite")
    assert resolve_trends_cache() == Path("/mnt/usb/thesis-ndltd/data/trends_cache.json")

    monkeypatch.setenv("NDLTD_DATA_DIR", "/tmp/ndltd-override-data")
    assert default_data_dir() == Path("/tmp/ndltd-override-data")
    assert pages_root() == Path("/tmp/ndltd-override-data/seo_pages")
    assert resolve_db_path() == Path("/tmp/ndltd-override-data/thesis_index.sqlite")
    monkeypatch.setenv("NDLTD_PAGES_DIR", "/tmp/ndltd-override-pages")
    monkeypatch.setenv("NDLTD_DB_PATH", "/tmp/ndltd-override.sqlite")
    monkeypatch.setenv("NDLTD_TRENDS_CACHE", "/tmp/ndltd-override-trends.json")
    assert pages_root() == Path("/tmp/ndltd-override-pages")
    assert resolve_db_path() == Path("/tmp/ndltd-override.sqlite")
    assert resolve_trends_cache() == Path("/tmp/ndltd-override-trends.json")


def test_readme_documents_persistent_ndltd_dir():
    readme = Path(__file__).resolve().parents[1] / "README.md"
    text = readme.read_text(encoding="utf-8")
    assert text.strip()
    assert "/mnt/usb/tmp/ndltd-data" not in text


def test_search_rejects_nul_bytes(client, ndltd_db):
    for params in (
        {"q": "論文\x00題目"},
        {"school": "國立臺灣大學\x00"},
        {"department": "資訊管理學系\x00x"},
        {"advisor": "林教授\x00"},
        {"degree": "碩士\x00"},
    ):
        resp = client.get("/api/ndltd/search", params=params)
        assert resp.status_code == 400, (params, resp.status_code, resp.text)
        detail = resp.json()["detail"]
        assert isinstance(detail, str)
        assert "查詢" in detail or "參數" in detail or "字元" in detail

    advisors = client.get("/api/ndltd/advisors", params={"advisor": "林\x00教授"})
    assert advisors.status_code == 400
    schools = client.get("/api/ndltd/schools", params={"school": "國立臺灣大學\x00"})
    assert schools.status_code == 400


def test_search_and_advisors_offset_capped_at_10000(client, ndltd_db):
    ok = client.get("/api/ndltd/search", params={"advisor": "林教授", "offset": 10000})
    assert ok.status_code == 200
    too_far = client.get("/api/ndltd/search", params={"advisor": "林教授", "offset": 10001})
    assert too_far.status_code == 422
    advisors_ok = client.get("/api/ndltd/advisors", params={"advisor": "林", "offset": 10000})
    assert advisors_ok.status_code == 200
    advisors_far = client.get("/api/ndltd/advisors", params={"advisor": "林", "offset": 10001})
    assert advisors_far.status_code == 422


def test_slow_sqlite_query_returns_timeout(client, ndltd_db, monkeypatch):
    from app.ndltd import query as query_mod

    monkeypatch.setattr(query_mod, "QUERY_TIMEOUT_SEC", 0)
    monkeypatch.setattr(query_mod, "QUERY_PROGRESS_OPS", 1)
    resp = client.get("/api/ndltd/search", params={"q": "大型語言"})
    assert resp.status_code in {503, 504}, resp.text
    detail = resp.json()["detail"]
    assert "逾時" in detail or "超時" in detail or "稍後" in detail


def test_safe_url_allows_only_https():
    src = Path(__file__).resolve().parents[1] / "web" / "src" / "NdltdSearchPanel.jsx"
    text = src.read_text(encoding="utf-8")
    assert "https?:" not in text
    match = re.search(r"function safeUrl\(url\) \{.*?\n\}", text, re.S)
    assert match, "找不到 safeUrl"
    script = (
        match.group(0)
        + "\nconst cases = "
        + json.dumps(
            [
                ["https://hdl.handle.net/11296/aaa", "https://hdl.handle.net/11296/aaa"],
                ["  https://example.com/x  ", "https://example.com/x"],
                ["http://example.com/x", ""],
                ["HTTP://example.com/x", ""],
                ["javascript:alert(1)", ""],
                ["//example.com/x", ""],
                ["", ""],
            ],
            ensure_ascii=False,
        )
        + ";\n"
        + "const out = cases.map(([input]) => safeUrl(input));\n"
        + "console.log(JSON.stringify(out));\n"
    )
    proc = subprocess.run(["node", "-e", script], check=False, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    expected = [
        "https://hdl.handle.net/11296/aaa",
        "https://example.com/x",
        "",
        "",
        "",
        "",
        "",
    ]
    assert got == expected
