from __future__ import annotations

import re
import threading
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO_PAGES = ROOT / "seo_pages"
ORIGIN = "https://thesis.tmfdesk.com"
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
NTU_SID = "s-0ae53f54ab"
TOPIC_SLUG = "jiao-yu"
KEY_PAGES = ("/", "/guide", "/pricing", "/oral", "/schools/", "/topics/")
CRAWL_TARGETS = ("/guide", "/pricing", "/oral", "/schools/", "/topics/")
PUBLIC_SPA_AND_LEGAL = (
    "/",
    "/guide",
    "/pricing",
    "/oral",
    "/about",
    "/privacy",
    "/terms",
    "/schools/",
    "/topics/",
)
HREF_RE = re.compile(r"""<a\b[^>]*\bhref\s*=\s*["']([^"']+)["']""", re.I)
CANONICAL_RE = re.compile(
    r"""<link\b[^>]*\brel\s*=\s*["']canonical["'][^>]*>|<link\b[^>]*\bhref\s*=\s*["'][^"']+["'][^>]*\brel\s*=\s*["']canonical["'][^>]*>""",
    re.I,
)
CANONICAL_HREF_RE = re.compile(
    r"""<link\b[^>]*\brel\s*=\s*["']canonical["'][^>]*\bhref\s*=\s*["']([^"']+)["']"""
    r"""|<link\b[^>]*\bhref\s*=\s*["']([^"']+)["'][^>]*\brel\s*=\s*["']canonical["']""",
    re.I,
)
HEAD_RE = re.compile(r"<head\b[^>]*>(.*?)</head>", re.I | re.S)
BODY_RE = re.compile(r"<body\b[^>]*>(.*?)</body>", re.I | re.S)
RELATED_TOPICS_RE = re.compile(
    r"""<(?:section|nav|div)\b[^>]*\bid\s*=\s*["']related-topics["'][^>]*>.*?</(?:section|nav|div)>""",
    re.I | re.S,
)
RELATED_SCHOOLS_RE = re.compile(
    r"""<(?:section|nav|div)\b[^>]*\bid\s*=\s*["']related-schools["'][^>]*>.*?</(?:section|nav|div)>""",
    re.I | re.S,
)
TOPIC_HTML_HREF_RE = re.compile(r"^/topics/([a-z0-9]+(?:-[a-z0-9]+)*)\.html$")
SCHOOL_HREF_RE = re.compile(r"^/schools/(s-[0-9a-f]+)/$")
RELATED_TOPICS_HEADINGS = ("相關主題", "熱門主題")
RELATED_SCHOOLS_HEADINGS = ("相關學校", "學校論文資料庫")
H2_RE = re.compile(r"<h2\b[^>]*>(.*?)</h2>", re.I | re.S)
H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")
NO_MATCH_SCHOOL = "s-2289dc0442"
NEIGHBOR_BLOCK_RE = re.compile(
    r"""<(?:section|nav|div)\b[^>]*\bid\s*=\s*["']related-topic-neighbors["'][^>]*>.*?</(?:section|nav|div)>""",
    re.I | re.S,
)


@pytest.fixture()
def repo_seo_pages(monkeypatch):
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    from app.ndltd import pages as ndltd_pages

    ndltd_pages.clear_sitemap_cache()
    _reset_ndltd_page_caches()
    return REPO_PAGES


def _local_path(href: str) -> str:
    raw = (href or "").strip()
    if raw.startswith(ORIGIN):
        raw = raw[len(ORIGIN) :] or "/"
    if raw.startswith("#") or raw.startswith("mailto:") or "://" in raw:
        return ""
    parsed = urlparse(raw)
    path = parsed.path or ""
    if not path.startswith("/"):
        return ""
    return path


def _href_paths(html: str) -> set[str]:
    paths: set[str] = set()
    for href in HREF_RE.findall(html or ""):
        path = _local_path(href)
        if path:
            paths.add(path)
    return paths


def _head_body(html: str) -> tuple[str, str]:
    head_match = HEAD_RE.search(html or "")
    body_match = BODY_RE.search(html or "")
    assert head_match, "missing <head>"
    assert body_match, "missing <body>"
    return head_match.group(1), body_match.group(1)


def _canonical_hrefs(fragment: str) -> list[str]:
    hrefs: list[str] = []
    for match in CANONICAL_HREF_RE.finditer(fragment or ""):
        hrefs.append(match.group(1) or match.group(2) or "")
    return hrefs


def _sitemap_locs(xml_text: str) -> list[str]:
    root = ElementTree.fromstring(xml_text)
    return [
        (node.text or "").strip()
        for node in root.findall(f"{SITEMAP_NS}url/{SITEMAP_NS}loc")
        if (node.text or "").strip()
    ]


def _path_from_loc(loc: str) -> str:
    parsed = urlparse(loc)
    path = parsed.path or "/"
    if parsed.query:
        return f"{path}?{parsed.query}"
    return path


def _school_ids() -> list[str]:
    schools = REPO_PAGES / "schools"
    return sorted(
        child.name
        for child in schools.iterdir()
        if child.is_dir() and re.fullmatch(r"s-[0-9a-f]+", child.name) and (child / "index.html").is_file()
    )


def _plain_text(value: str) -> str:
    text = TAG_RE.sub("", value or "")
    return re.sub(r"\s+", " ", text).strip()


def _block_heading(block: str) -> str:
    match = H2_RE.search(block or "")
    return _plain_text(match.group(1) if match else "")


def _topic_keywords() -> dict[str, str]:
    keywords: dict[str, str] = {}
    suffix = "相關博碩士論文與研究趨勢"
    for path in sorted((REPO_PAGES / "topics").glob("*.html")):
        if path.name == "index.html":
            continue
        match = H1_RE.search(path.read_text(encoding="utf-8"))
        text = _plain_text(match.group(1) if match else "")
        if text.endswith(suffix):
            text = text[: -len(suffix)].strip()
        keywords[path.stem] = text or path.stem
    return keywords


def _keyword_in_text(keyword: str, text: str) -> bool:
    needle = (keyword or "").strip()
    if len(needle) < 2:
        return False
    if needle.isascii():
        return needle.lower() in text.lower()
    return needle in text


def _reset_ndltd_page_caches() -> None:
    from app.ndltd import pages as ndltd_pages

    ndltd_pages.clear_sitemap_cache()
    clearer = getattr(ndltd_pages, "clear_page_caches", None)
    if callable(clearer):
        clearer()
        return
    for name in (
        "_school_name_cache",
        "_school_name_to_sid_cache",
        "_topic_catalog_cache",
        "_topic_rank_cache",
    ):
        if hasattr(ndltd_pages, name):
            setattr(ndltd_pages, name, None)


def test_key_pages_link_to_guide_pricing_oral_schools_topics(client, repo_seo_pages):
    school = client.get(f"/schools/{NTU_SID}/")
    topic = client.get(f"/topics/{TOPIC_SLUG}.html")
    assert school.status_code == 200
    assert topic.status_code == 200

    pages = {path: client.get(path) for path in KEY_PAGES}
    pages[f"/schools/{NTU_SID}/"] = school
    pages[f"/topics/{TOPIC_SLUG}.html"] = topic

    inbound: dict[str, set[str]] = {target: set() for target in CRAWL_TARGETS}
    for path, response in pages.items():
        assert response.status_code == 200, path
        hrefs = _href_paths(response.text)
        for target in CRAWL_TARGETS:
            if path.rstrip("/") == target.rstrip("/"):
                continue
            assert target in hrefs, f"{path} missing crawlable link to {target}"
            inbound[target].add(path)

    for target, sources in inbound.items():
        assert len(sources) >= 3, f"{target} is linked from too few key pages: {sorted(sources)}"


def test_guide_pricing_oral_fallback_exposes_site_navigation(client):
    for path in ("/guide", "/pricing", "/oral"):
        response = client.get(path)
        assert response.status_code == 200, path
        hrefs = _href_paths(response.text)
        for target in ("/", "/guide", "/pricing", "/oral", "/schools/", "/topics/"):
            assert target in hrefs, f"{path} missing {target}"
        assert 'id="spa-internal-links"' in response.text
        assert response.text.count('id="spa-internal-links"') == 1


def test_schools_overview_and_topic_pages_link_to_schools_hub(client, repo_seo_pages):
    overview = client.get("/schools/")
    topics = client.get("/topics/")
    topic = client.get(f"/topics/{TOPIC_SLUG}.html")
    for response in (overview, topics, topic):
        assert response.status_code == 200
        assert "/schools/" in _href_paths(response.text)


def test_every_school_and_topic_detail_has_related_cross_links(client, repo_seo_pages):
    school_ids = _school_ids()
    assert len(school_ids) == 143

    sitemap = client.get("/sitemap-topics.xml")
    assert sitemap.status_code == 200
    topic_paths = [
        _path_from_loc(loc)
        for loc in _sitemap_locs(sitemap.text)
        if _path_from_loc(loc).startswith("/topics/") and _path_from_loc(loc).endswith(".html")
    ]
    assert topic_paths, "sitemap-topics.xml has no topic pages"

    checked_targets: dict[str, int] = {}

    def assert_ok(path: str) -> None:
        if path in checked_targets:
            assert checked_targets[path] == 200, path
            return
        response = client.get(path)
        checked_targets[path] = response.status_code
        assert response.status_code == 200, path

    for sid in school_ids:
        response = client.get(f"/schools/{sid}/")
        assert response.status_code == 200, sid
        html = response.text
        block = RELATED_TOPICS_RE.search(html)
        assert block, f"{sid} missing related-topics block"
        heading = _block_heading(block.group(0))
        assert heading in RELATED_TOPICS_HEADINGS, f"{sid} unexpected related-topics heading {heading!r}"
        assert heading in html, sid
        topic_hrefs = [
            _local_path(href)
            for href in HREF_RE.findall(block.group(0))
            if TOPIC_HTML_HREF_RE.fullmatch(_local_path(href) or "")
        ]
        assert topic_hrefs, f"{sid} related-topics has no /topics/*.html links"
        assert html.count('id="related-topics"') == 1, sid
        for href in topic_hrefs:
            assert_ok(href)

        from app.ndltd.pages import rewrite_html

        raw = (REPO_PAGES / "schools" / sid / "index.html").read_text(encoding="utf-8")
        once = rewrite_html(raw, "school", school_id=sid)
        twice = rewrite_html(once, "school", school_id=sid)
        assert once == twice
        assert once.count('id="related-topics"') == 1

    for path in topic_paths:
        response = client.get(path)
        assert response.status_code == 200, path
        html = response.text
        block = RELATED_SCHOOLS_RE.search(html)
        assert block, f"{path} missing related-schools block"
        heading = _block_heading(block.group(0))
        assert heading in RELATED_SCHOOLS_HEADINGS, f"{path} unexpected related-schools heading {heading!r}"
        assert heading in html, path
        school_hrefs = [
            _local_path(href)
            for href in HREF_RE.findall(block.group(0))
            if SCHOOL_HREF_RE.fullmatch(_local_path(href) or "")
        ]
        assert school_hrefs, f"{path} related-schools has no /schools/s-*/ links"
        assert html.count('id="related-schools"') == 1, path
        for href in school_hrefs:
            assert_ok(href)

        from app.ndltd.pages import rewrite_html

        slug = path.rsplit("/", 1)[-1][: -len(".html")]
        raw = (REPO_PAGES / "topics" / f"{slug}.html").read_text(encoding="utf-8")
        once = rewrite_html(raw, "topic")
        twice = rewrite_html(once, "topic")
        assert once == twice
        assert once.count('id="related-schools"') == 1


def test_topic_html_trailing_slash_redirects_permanently(client, repo_seo_pages):
    sitemap = client.get("/sitemap-topics.xml")
    assert sitemap.status_code == 200
    topic_paths = [
        _path_from_loc(loc)
        for loc in _sitemap_locs(sitemap.text)
        if _path_from_loc(loc).startswith("/topics/") and _path_from_loc(loc).endswith(".html")
    ]
    assert len(topic_paths) >= 90

    for path in topic_paths:
        slashed = f"{path}/"
        for method in ("GET", "HEAD"):
            response = client.request(method, slashed, follow_redirects=False)
            assert response.status_code == 301, f"{method} {slashed} -> {response.status_code}"
            location = response.headers.get("location", "")
            assert _local_path(location) == path or location.endswith(path), (
                f"{method} {slashed} Location={location!r}"
            )
            assert not location.rstrip("/").endswith(".html/"), location

        queried = client.get(f"{slashed}?from=gsc", follow_redirects=False)
        assert queried.status_code == 301
        location = queried.headers.get("location", "")
        assert path in location
        assert "from=gsc" in location

    missing = client.get("/topics/this-topic-does-not-exist.html/", follow_redirects=False)
    assert missing.status_code == 404
    missing_head = client.head("/topics/this-topic-does-not-exist.html/", follow_redirects=False)
    assert missing_head.status_code == 404

    index_slash = client.get("/topics/index.html/", follow_redirects=False)
    assert index_slash.status_code == 301
    assert _local_path(index_slash.headers.get("location", "")) in {"/topics/", "/topics"}

    deprecated = client.get("/topics/sheng-cheng-shi.html/", follow_redirects=False)
    assert deprecated.status_code == 301
    loc = deprecated.headers.get("location", "")
    assert loc
    followed = client.get("/topics/sheng-cheng-shi.html/", follow_redirects=True)
    assert followed.status_code == 200
    assert followed.url.path.rstrip("/") != "/topics/sheng-cheng-shi.html"


def test_public_pages_canonical_lives_in_head_only(client, repo_seo_pages):
    paths = list(PUBLIC_SPA_AND_LEGAL)
    paths.extend(f"/schools/{sid}/" for sid in _school_ids())
    sitemap_schools = client.get("/sitemap-schools.xml")
    assert sitemap_schools.status_code == 200
    for loc in _sitemap_locs(sitemap_schools.text):
        path = _path_from_loc(loc)
        if path not in paths:
            paths.append(path)
    sitemap_topics = client.get("/sitemap-topics.xml")
    assert sitemap_topics.status_code == 200
    for loc in _sitemap_locs(sitemap_topics.text):
        path = _path_from_loc(loc)
        if path not in paths:
            paths.append(path)

    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, path
        head, body = _head_body(response.text)
        head_canonicals = _canonical_hrefs(head)
        assert head_canonicals, f"{path} missing canonical in <head>"
        assert CANONICAL_RE.search(head), f"{path} canonical tag not in <head>"
        assert not CANONICAL_RE.search(body), f"{path} canonical leaked into <body>"
        assert 'rel="canonical"' not in body and "rel='canonical'" not in body, path


def test_sitemap_urls_return_200_and_canonical_matches_loc(client, repo_seo_pages):
    sitemap_names = ("/sitemap.xml", "/sitemap-schools.xml", "/sitemap-topics.xml")
    for name in sitemap_names:
        sitemap = client.get(name)
        assert sitemap.status_code == 200, name
        locs = _sitemap_locs(sitemap.text)
        assert locs, name
        for loc in locs:
            path = _path_from_loc(loc)
            response = client.get(path)
            assert response.status_code == 200, f"{name} {loc} -> {response.status_code}"
            head, body = _head_body(response.text)
            canonicals = _canonical_hrefs(head)
            assert canonicals, f"{loc} missing canonical"
            assert canonicals[0] == loc, f"{loc} canonical={canonicals[0]!r}"
            assert not CANONICAL_RE.search(body), f"{loc} canonical in body"


def test_topic_catalog_and_school_names_read_only_file_prefixes(repo_seo_pages, monkeypatch):
    from app.ndltd import pages as ndltd_pages

    html_opens: list[tuple[str, int | None]] = []
    original_open = Path.open
    original_read_text = Path.read_text

    def tracking_open(self, *args, **kwargs):
        handle = original_open(self, *args, **kwargs)
        path_str = str(self).replace("\\", "/")
        if self.suffix == ".html" and ("/topics/" in path_str or "/schools/" in path_str):
            original_read = handle.read

            def limited_read(size: int = -1):
                html_opens.append((path_str, None if size is None else int(size)))
                return original_read(size)

            handle.read = limited_read  # type: ignore[method-assign]
        return handle

    def forbidden_full_read(self, *args, **kwargs):
        path_str = str(self).replace("\\", "/")
        if self.suffix == ".html" and ("/topics/" in path_str or "/schools/" in path_str):
            raise AssertionError(f"full read_text() used for {path_str}")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracking_open)
    monkeypatch.setattr(Path, "read_text", forbidden_full_read)
    _reset_ndltd_page_caches()

    catalog = ndltd_pages.canonical_topic_catalog()
    names = ndltd_pages.school_name_map()
    reverse = ndltd_pages.school_name_to_sid()
    assert catalog
    assert names
    assert reverse

    topic_reads = [item for item in html_opens if "/topics/" in item[0]]
    school_reads = [item for item in html_opens if "/schools/" in item[0]]
    assert topic_reads, "canonical_topic_catalog did not read topic HTML prefixes"
    assert school_reads, "school_name_map did not read school HTML prefixes"
    for path_str, size in topic_reads:
        assert size == 8000, f"{path_str} read size {size}"
    for path_str, size in school_reads:
        assert size == 12000, f"{path_str} read size {size}"

    exists_reads_before = list(html_opens)
    assert ndltd_pages._topic_html_exists(TOPIC_SLUG) is True
    assert ndltd_pages._topic_html_exists("this-topic-does-not-exist") is False
    assert html_opens == exists_reads_before


def test_topic_catalog_rebuild_uses_cache_lock(repo_seo_pages):
    from app.ndltd import pages as ndltd_pages

    lock = getattr(ndltd_pages, "_topic_catalog_lock", None) or getattr(ndltd_pages, "_page_cache_lock", None)
    assert lock is not None
    assert isinstance(lock, type(threading.Lock()))

    _reset_ndltd_page_caches()
    results: list[list[tuple[str, str]]] = []

    def worker() -> None:
        results.append(ndltd_pages.canonical_topic_catalog())

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 8
    assert all(item == results[0] for item in results)
    assert results[0]


def test_school_related_topics_require_keyword_match_or_hot_heading(client, repo_seo_pages, monkeypatch):
    from app.ndltd import pages as ndltd_pages

    keywords = _topic_keywords()
    unmatched_checked = 0
    matched_checked = 0

    for sid in _school_ids():
        raw = (REPO_PAGES / "schools" / sid / "index.html").read_text(encoding="utf-8")
        page_text = _plain_text(raw)
        matched_slugs = {
            slug
            for slug, keyword in keywords.items()
            if _keyword_in_text(keyword, page_text) and slug not in {"sheng-cheng-shi"}
        }
        response = client.get(f"/schools/{sid}/")
        assert response.status_code == 200, sid
        block = RELATED_TOPICS_RE.search(response.text)
        assert block, sid
        heading = _block_heading(block.group(0))
        hrefs = [
            TOPIC_HTML_HREF_RE.fullmatch(_local_path(href) or "")
            for href in HREF_RE.findall(block.group(0))
        ]
        listed = [match.group(1) for match in hrefs if match]
        assert listed, sid
        if matched_slugs:
            assert heading == "相關主題", sid
            for slug in listed:
                assert slug in matched_slugs, f"{sid} listed unmatched topic {slug}"
            matched_checked += 1
        else:
            assert heading == "熱門主題", sid
            assert "相關主題" not in block.group(0)
            unmatched_checked += 1

    assert matched_checked >= 1
    assert unmatched_checked >= 1
    unmatched = client.get(f"/schools/{NO_MATCH_SCHOOL}/")
    assert unmatched.status_code == 200
    unmatched_block = RELATED_TOPICS_RE.search(unmatched.text)
    assert unmatched_block
    assert _block_heading(unmatched_block.group(0)) == "熱門主題"

    monkeypatch.setattr(
        ndltd_pages,
        "canonical_topic_catalog",
        lambda: [("jiao-yu", "教"), ("fa-lv", "法律"), ("yun-dong", "運動")],
    )
    html = (
        "<html><head></head><body><main>"
        "<h1>測試學校博碩士論文統計</h1><p>本校法律學系與運動科學研究。</p>"
        "</main></body></html>"
    )
    rewritten = ndltd_pages.rewrite_html(html, "school", school_id="s-0ae53f54ab")
    block = RELATED_TOPICS_RE.search(rewritten)
    assert block
    listed = [
        match.group(1)
        for href in HREF_RE.findall(block.group(0))
        if (match := TOPIC_HTML_HREF_RE.fullmatch(_local_path(href) or ""))
    ]
    assert "fa-lv" in listed
    assert "yun-dong" in listed
    assert "jiao-yu" not in listed
    assert _block_heading(block.group(0)) == "相關主題"


def test_topic_related_schools_require_page_appearance_or_neutral_heading(client, repo_seo_pages):
    from app.ndltd import pages as ndltd_pages

    sitemap = client.get("/sitemap-topics.xml")
    topic_paths = [
        _path_from_loc(loc)
        for loc in _sitemap_locs(sitemap.text)
        if _path_from_loc(loc).startswith("/topics/") and _path_from_loc(loc).endswith(".html")
    ]
    name_to_sid = ndltd_pages.school_name_to_sid()
    sid_to_name = ndltd_pages.school_name_map()

    for path in topic_paths:
        slug = path.rsplit("/", 1)[-1][: -len(".html")]
        raw = (REPO_PAGES / "topics" / f"{slug}.html").read_text(encoding="utf-8")
        raw_text = _plain_text(raw)
        response = client.get(path)
        assert response.status_code == 200, path
        block = RELATED_SCHOOLS_RE.search(response.text)
        assert block, path
        heading = _block_heading(block.group(0))
        listed_sids = [
            match.group(1)
            for href in HREF_RE.findall(block.group(0))
            if (match := SCHOOL_HREF_RE.fullmatch(_local_path(href) or ""))
        ]
        assert listed_sids, path
        appearing = {
            sid
            for name, sid in name_to_sid.items()
            if name and name in raw
        }
        appearing.update(sid for sid, name in sid_to_name.items() if name and name in raw_text)
        if appearing:
            assert heading == "相關學校", path
            for sid in listed_sids:
                name = sid_to_name.get(sid, "")
                assert sid in appearing or (name and name in raw) or (name and name in raw_text), (
                    f"{path} listed school {sid} {name} not present on topic page"
                )
        else:
            assert heading == "學校論文資料庫", path
            assert "相關學校" not in block.group(0)

    empty_html = (
        "<html><head>"
        '<link rel="canonical" href="https://thesis.tmfdesk.com/topics/jiao-yu.html">'
        "</head><body><main><h1>教育相關博碩士論文與研究趨勢</h1>"
        "<p>本頁沒有學校名稱。</p></main></body></html>"
    )
    rewritten = ndltd_pages.rewrite_html(empty_html, "topic")
    block = RELATED_SCHOOLS_RE.search(rewritten)
    assert block
    assert _block_heading(block.group(0)) == "學校論文資料庫"
    assert "相關學校" not in block.group(0)
    assert rewritten.count('id="related-schools"') == 1


def test_topic_neighbor_links_are_keyword_similar_or_neutrally_labeled(client, repo_seo_pages):
    keywords = _topic_keywords()
    response = client.get(f"/topics/{TOPIC_SLUG}.html")
    assert response.status_code == 200
    block = NEIGHBOR_BLOCK_RE.search(response.text)
    assert block, "missing related-topic-neighbors block"
    heading = _block_heading(block.group(0))
    assert heading in {"更多論文主題", "其他相關主題"}
    listed = [
        match.group(1)
        for href in HREF_RE.findall(block.group(0))
        if (match := TOPIC_HTML_HREF_RE.fullmatch(_local_path(href) or ""))
    ]
    assert listed
    assert TOPIC_SLUG not in listed
    current = keywords[TOPIC_SLUG]
    similar = []
    for slug in listed:
        other = keywords.get(slug, slug)
        if current in other or other in current:
            similar.append(slug)
            continue
        grams_a = {current[i : i + 2] for i in range(len(current) - 1)}
        grams_b = {other[i : i + 2] for i in range(len(other) - 1)}
        if grams_a & grams_b:
            similar.append(slug)
    if heading == "其他相關主題":
        assert similar, "其他相關主題 must share keyword similarity"
        assert len(similar) == len(listed)
    else:
        assert heading == "更多論文主題"
        assert "其他相關主題" not in block.group(0)
        assert "相關主題" not in heading


def test_honest_theses_note_regex_keeps_non_greedy_ul_match():
    from app.ndltd import pages as ndltd_pages
    import inspect

    source = inspect.getsource(ndltd_pages._rewrite_honest_theses_headings)
    assert r'<ul class="theses">.*?</ul>' in source or r"<ul class=\"theses\">.*?</ul>" in source
    html = (
        '<h2>代表性論文</h2>'
        '<ul class="theses"><li>甲・博士・</li><li>乙・碩士・</li></ul>'
        '<p class="note">舊說明</p>'
        '<ul class="other"><li>keep</li></ul>'
        '<p class="note">後續說明不可被吃掉</p>'
    )
    rewritten = ndltd_pages._rewrite_honest_theses_headings(html)
    assert "後續說明不可被吃掉" in rewritten
    assert rewritten.count('<p class="note">') == 2
    once = rewritten
    twice = ndltd_pages._rewrite_honest_theses_headings(once)
    assert twice == once
