from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from xml.etree import ElementTree

from starlette.requests import Request

ROOT = Path(__file__).resolve().parents[1]
LANDING_DATA = ROOT / "web" / "src" / "landing" / "landingData.js"
REPO_PAGES = ROOT / "seo_pages"
NTU_SID = "s-0ae53f54ab"
ORIGIN = "https://thesis.tmfdesk.com"
HTML_CACHE = "public, max-age=60, s-maxage=300, stale-while-revalidate=60"
SITEMAP_CACHE = "public, max-age=300, s-maxage=3600"
ROBOTS_CACHE = "public, max-age=14400"
CSS_CACHE = "public, max-age=3600"
JSON_LD_RE = re.compile(
    r"""<script\s+type=["']application/ld\+json["']>(.*?)</script>""",
    re.I | re.S,
)
FAQ_ITEM_RE = re.compile(
    r'question:\s*"((?:\\.|[^"\\])*)"\s*,\s*answer:\s*"((?:\\.|[^"\\])*)"',
    re.S,
)
PUBLIC_HTML_PATHS = ("/", "/guide", "/guide/", "/pricing", "/pricing/", "/oral", "/oral/")
INDEXABLE_SITEMAP_URLS = (
    f"{ORIGIN}/",
    f"{ORIGIN}/guide",
    f"{ORIGIN}/pricing",
    f"{ORIGIN}/oral",
    f"{ORIGIN}/schools/",
    f"{ORIGIN}/topics/",
)
LEGAL_PATHS = ("/about", "/privacy", "/terms")


def _request(
    method: str = "GET",
    headers: dict[str, str] | list[tuple[str, str]] | None = None,
) -> Request:
    raw_headers = []
    if isinstance(headers, dict):
        items = list(headers.items())
    else:
        items = list(headers or [])
    for key, value in items:
        raw_headers.append((key.lower().encode("latin-1"), value.encode("latin-1")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": raw_headers,
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    return Request(scope)


def _landing_faq() -> list[tuple[str, str]]:
    source = LANDING_DATA.read_text(encoding="utf-8")
    start = source.index("export const LANDING_FAQ")
    end = source.index("export const LANDING_PLANS")
    items = FAQ_ITEM_RE.findall(source[start:end])
    assert len(items) == 5
    return [(question, answer) for question, answer in items]


def _json_ld_payloads(html: str) -> list[object]:
    payloads = []
    for raw in JSON_LD_RE.findall(html):
        payloads.append(json.loads(raw))
    return payloads


def _graph_types(payload: object) -> set[str]:
    if not isinstance(payload, dict):
        return set()
    graph = payload.get("@graph")
    if isinstance(graph, list):
        return {str(node.get("@type")) for node in graph if isinstance(node, dict)}
    node_type = payload.get("@type")
    return {str(node_type)} if node_type else set()


def _header_names(response) -> set[str]:
    return {key.lower() for key in response.headers.keys()}


def test_weak_etag_uses_sha256_prefix():
    from app.seo import weak_etag

    body = "論文格式健檢".encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    assert weak_etag(body) == f'W/"{digest[:16]}"'
    assert weak_etag(b"") == f'W/"{hashlib.sha256(b"").hexdigest()[:16]}"'


def test_conditional_public_response_etag_cache_and_charset():
    from app.seo import conditional_public_response, weak_etag

    html = "<p>使用說明</p>"
    response = conditional_public_response(
        _request("GET"),
        html,
        "text/html; charset=utf-8",
        HTML_CACHE,
    )
    body = html.encode("utf-8")
    assert response.status_code == 200
    assert response.body == body
    assert response.headers["etag"] == weak_etag(body)
    assert response.headers["cache-control"] == HTML_CACHE
    assert response.headers["content-type"] == "text/html; charset=utf-8"

    xml = conditional_public_response(
        _request("GET"),
        "<urlset />",
        "application/xml; charset=utf-8",
        SITEMAP_CACHE,
    )
    assert xml.headers["content-type"] == "application/xml; charset=utf-8"

    plain = conditional_public_response(
        _request("GET"),
        "User-agent: *\n",
        "text/plain; charset=utf-8",
        ROBOTS_CACHE,
    )
    assert plain.headers["content-type"] == "text/plain; charset=utf-8"

    css = conditional_public_response(
        _request("GET"),
        b"body{color:#000}",
        "text/css; charset=utf-8",
        CSS_CACHE,
    )
    assert css.headers["content-type"] == "text/css; charset=utf-8"


def test_conditional_public_response_if_none_match_variants():
    from app.seo import conditional_public_response, weak_etag

    body = b"cache-body"
    etag = weak_etag(body)
    opaque = etag[3:-1]
    cases = (
        etag,
        f'"{opaque}"',
        f'W/"{opaque}"',
        f'  {etag}  ',
        f'"other", {etag}',
        f'W/"deadbeef", "{opaque}"',
        "*",
        " * ",
    )
    for header in cases:
        response = conditional_public_response(
            _request("GET", {"If-None-Match": header}),
            body,
            "text/plain; charset=utf-8",
            HTML_CACHE,
        )
        assert response.status_code == 304, header
        assert response.body == b""
        assert response.headers["etag"] == etag
        assert response.headers["cache-control"] == HTML_CACHE

    miss = conditional_public_response(
        _request("GET", {"If-None-Match": 'W/"ffffffffffffffff"'}),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert miss.status_code == 200
    assert miss.body == body

    quoted_star = conditional_public_response(
        _request("GET", {"If-None-Match": '"abc,*,def"'}),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert quoted_star.status_code == 200
    assert quoted_star.body == body

    mixed_star = conditional_public_response(
        _request("GET", {"If-None-Match": ' "nope" , * '}),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert mixed_star.status_code == 200
    assert mixed_star.body == body

    quoted_list = conditional_public_response(
        _request("GET", {"If-None-Match": f'"abc,*,def", {etag}'}),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert quoted_list.status_code == 304
    assert quoted_list.body == b""


def test_conditional_public_response_if_none_match_multiple_headers():
    from app.seo import conditional_public_response, weak_etag

    body = b"cache-body"
    etag = weak_etag(body)
    response = conditional_public_response(
        _request(
            "GET",
            [
                ("If-None-Match", 'W/"ffffffffffffffff"'),
                ("If-None-Match", etag),
            ],
        ),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert response.status_code == 304
    assert response.body == b""
    assert response.headers["etag"] == etag
    assert response.headers["cache-control"] == HTML_CACHE


def test_conditional_public_response_if_none_match_trailing_garbage_is_invalid():
    from app.seo import conditional_public_response, weak_etag

    body = b"cache-body"
    etag = weak_etag(body)
    response = conditional_public_response(
        _request("GET", {"If-None-Match": f"{etag}garbage"}),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert response.status_code == 200
    assert response.body == body
    assert response.headers["etag"] == etag
    assert response.headers["cache-control"] == HTML_CACHE


def test_conditional_public_response_if_none_match_rfc9110_list_and_combine():
    from app.seo import conditional_public_response, weak_etag

    body = b"cache-body"
    etag = weak_etag(body)

    illegal_with_valid = conditional_public_response(
        _request("GET", {"If-None-Match": f'"bad tag", {etag}'}),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert illegal_with_valid.status_code == 200
    assert illegal_with_valid.body == body

    control_with_valid = conditional_public_response(
        _request("GET", {"If-None-Match": f'"bad\x01tag", {etag}'}),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert control_with_valid.status_code == 200
    assert control_with_valid.body == body

    empty_elements = conditional_public_response(
        _request("GET", {"If-None-Match": f", , {etag} , "}),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert empty_elements.status_code == 304
    assert empty_elements.body == b""
    assert empty_elements.headers["etag"] == etag

    star_and_tag_fields = conditional_public_response(
        _request(
            "GET",
            [
                ("If-None-Match", "*"),
                ("If-None-Match", etag),
            ],
        ),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert star_and_tag_fields.status_code == 200
    assert star_and_tag_fields.body == body

    valid_and_invalid_fields = conditional_public_response(
        _request(
            "GET",
            [
                ("If-None-Match", etag),
                ("If-None-Match", "not-an-etag"),
            ],
        ),
        body,
        "text/plain; charset=utf-8",
        HTML_CACHE,
    )
    assert valid_and_invalid_fields.status_code == 200
    assert valid_and_invalid_fields.body == body



def test_conditional_public_response_head_and_non_200():
    from app.seo import conditional_public_response, weak_etag

    body = "公開內容".encode("utf-8")
    etag = weak_etag(body)
    head = conditional_public_response(
        _request("HEAD"),
        body,
        "text/html; charset=utf-8",
        HTML_CACHE,
    )
    assert head.status_code == 200
    assert head.body == b""
    assert head.headers["content-length"] == str(len(body))
    assert head.headers["etag"] == etag
    assert head.headers["cache-control"] == HTML_CACHE

    head_304 = conditional_public_response(
        _request("HEAD", {"If-None-Match": etag}),
        body,
        "text/html; charset=utf-8",
        HTML_CACHE,
    )
    assert head_304.status_code == 304
    assert head_304.body == b""
    assert head_304.headers["etag"] == etag
    assert head_304.headers["cache-control"] == HTML_CACHE

    error = conditional_public_response(
        _request("GET", {"If-None-Match": etag}),
        body,
        "text/html; charset=utf-8",
        HTML_CACHE,
        status_code=503,
    )
    assert error.status_code == 503
    assert error.body == body
    assert "cache-control" not in _header_names(error)
    assert "etag" not in _header_names(error)


def test_public_routes_cache_etag_and_304(client):
    routes = {
        "/": HTML_CACHE,
        "/guide": HTML_CACHE,
        "/guide/": HTML_CACHE,
        "/pricing": HTML_CACHE,
        "/pricing/": HTML_CACHE,
        "/oral": HTML_CACHE,
        "/oral/": HTML_CACHE,
        "/sitemap.xml": SITEMAP_CACHE,
        "/robots.txt": ROBOTS_CACHE,
        "/schools/": HTML_CACHE,
        "/topics/": HTML_CACHE,
        "/schools/assets/style.css": CSS_CACHE,
        "/sitemap-ndltd-index.xml": SITEMAP_CACHE,
    }
    for path, cache_control in routes.items():
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["cache-control"] == cache_control, path
        etag = response.headers.get("etag")
        assert etag and etag.startswith('W/"') and etag.endswith('"'), path
        assert "vary" not in _header_names(response) or "cookie" not in (
            response.headers.get("vary") or ""
        ).lower(), path

        cached = client.get(path, headers={"If-None-Match": etag})
        assert cached.status_code == 304, path
        assert cached.content == b""
        assert cached.headers["etag"] == etag
        assert cached.headers["cache-control"] == cache_control

        head = client.head(path)
        assert head.status_code == 200, path
        assert head.content == b""
        assert head.headers["etag"] == etag
        assert head.headers["cache-control"] == cache_control
        assert head.headers["content-length"] == str(len(response.content))


def test_private_routes_remain_no_store(client):
    for path in (
        "/api/session",
        "/api/billing/plans",
        "/member",
        "/_member",
        "/_member/me",
    ):
        response = client.get(path)
        assert response.headers.get("cache-control") == "no-store", path


def test_origin_check_failure_api_error_has_security_and_no_store(client):
    response = client.post(
        "/api/billing/orders",
        json={"plan_id": "single_fix"},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "來源檢查失敗"
    assert response.headers.get("cache-control") == "no-store"
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"
    assert response.headers.get("referrer-policy") == "same-origin"
    assert "content-security-policy" in _header_names(response)


def test_set_cookie_forces_private_no_store_and_strips_etag(client, monkeypatch):
    from app import main as main_mod

    original = main_mod._spa_index_response

    def wrapped(request, route=None):
        response = original(request, route)
        response.set_cookie("bao39_probe", "1")
        return response

    monkeypatch.setattr(main_mod, "_spa_index_response", wrapped)
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert "etag" not in _header_names(response)
    vary = (response.headers.get("vary") or "").lower()
    assert "cookie" not in vary


def test_public_html_does_not_add_vary_cookie(client):
    for path in PUBLIC_HTML_PATHS:
        response = client.get(path)
        vary = (response.headers.get("vary") or "").lower()
        assert "cookie" not in vary, path


def test_spa_subroutes_meta_jsonld_ssr_and_cta(client):
    faq_items = _landing_faq()
    cases = {
        "/guide": {
            "title": "使用說明｜論文格式健檢",
            "canonical": f"{ORIGIN}/guide",
            "breadcrumb": "使用說明",
            "cta": '<a href="/#upload">回到首頁開始健檢</a>',
            "types": {"BreadcrumbList", "WebPage", "FAQPage", "HowTo"},
        },
        "/pricing": {
            "title": "價格與訂單｜論文格式健檢",
            "canonical": f"{ORIGIN}/pricing",
            "breadcrumb": "價格與方案",
            "cta": '<a href="/#upload">開始免費健檢</a>',
            "types": {"BreadcrumbList", "WebPage"},
        },
        "/oral": {
            "title": "口試練習｜論文格式健檢",
            "canonical": f"{ORIGIN}/oral",
            "breadcrumb": "口試練習",
            "description": "貼上論文摘要或上傳文字檔，產生口試練習題。此功能不會改動你的論文檔案。",
            "heading": "口試練習",
            "hero": "可貼上摘要或上傳文字檔，產生口試練習題。這不會改動你的論文檔案。",
            "panel": "可貼上論文摘要或章節文字，或上傳 .docx／.txt。免費顯示 3 題完整內容，其餘題目需解鎖。",
            "cta": '<a href="/#upload">回到首頁免費健檢</a>',
            "types": {"BreadcrumbList", "WebPage"},
        },
    }
    home = client.get("/")
    assert home.status_code == 200
    assert 'id="upload"' in home.text
    assert "拖放 .docx 到這裡，或點擊選擇檔案" in home.text
    home_ld = _json_ld_payloads(home.text)
    assert home_ld
    assert home_ld[0].get("@type") == "WebApplication"

    for path, expected in cases.items():
        response = client.get(path)
        html = response.text
        description_match = re.search(
            r'<meta\s+name="description"\s+content="([^"]*)"',
            html,
            re.I,
        )
        assert description_match, path
        description = description_match.group(1)
        assert f"<title>{expected['title']}</title>" in html, path
        assert f'rel="canonical" href="{expected["canonical"]}"' in html, path
        assert f'property="og:description" content="{description}"' in html, path
        assert f'name="twitter:description" content="{description}"' in html, path
        assert 'id="root"' in html, path
        assert "spa-subpage" in html, path
        assert "html.spa-subpage #static-fallback" in html, path
        assert "/_member/member.js?v=1" in html, path
        assert 'data-site="thesis"' in html, path
        assert expected["cta"] in html, path
        payloads = _json_ld_payloads(html)
        assert payloads, path
        payload = payloads[0]
        assert payload.get("@type") != "WebApplication", path
        assert _graph_types(payload) == expected["types"], path
        graph = payload["@graph"]
        crumbs = next(node for node in graph if node.get("@type") == "BreadcrumbList")
        names = [item["name"] for item in crumbs["itemListElement"]]
        assert names == ["首頁", expected["breadcrumb"]], path
        webpage = next(node for node in graph if node.get("@type") == "WebPage")
        assert webpage["url"] == expected["canonical"]
        assert webpage["@id"] == expected["canonical"]
        assert webpage["name"] == expected["title"]
        serialized = json.dumps(payload, ensure_ascii=False)
        assert "AggregateRating" not in serialized
        assert '"review"' not in serialized.lower()
        assert "WebApplication" not in serialized

        if path == "/guide":
            for step in ("先看問題", "知道怎麼改", "原檔不會被覆寫"):
                assert step in html
            for question, answer in faq_items:
                assert question in html
                assert answer in html
            faq_page = next(node for node in graph if node.get("@type") == "FAQPage")
            entities = faq_page["mainEntity"]
            assert len(entities) == 5
            assert len(entities) == len(faq_items)
            for entity, (question, answer) in zip(entities, faq_items):
                assert entity["name"] == question
                assert entity["acceptedAnswer"]["text"] == answer
            howto = next(node for node in graph if node.get("@type") == "HowTo")
            assert [step["name"] for step in howto["step"]] == [
                "先看問題",
                "知道怎麼改",
                "原檔不會被覆寫",
            ]
        if path == "/pricing":
            for token in ("NT$0", "NT$149", "NT$399", "即將開放"):
                assert token in html
            assert (
                "目前尚未開放線上付款，付費方案即將開放；付款方式、發票開立與退款方式會在開放付款時於本站公告。免費健檢不受影響，可直接使用。"
                in html
            )
            assert "NT$0" in serialized
            assert "NT$149" in serialized or '"149"' in serialized
            assert "NT$399" in serialized or '"399"' in serialized
        if path == "/oral":
            assert description == expected["description"]
            assert webpage["description"] == expected["description"]
            assert f'<h1 class="hero-title">{expected["heading"]}</h1>' in html
            assert expected["hero"] in html
            assert expected["panel"] in html
            assert expected["heading"] in serialized
            assert "口試簡報草稿" not in html
            assert "口試簡報草稿" not in serialized


def test_sitemap_lists_indexable_urls_and_excludes_legal_pages(client):
    response = client.get("/sitemap.xml")
    assert response.status_code == 200
    root = ElementTree.fromstring(response.content)
    locs = [
        node.text or ""
        for node in root.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url/{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
    ]
    for url in INDEXABLE_SITEMAP_URLS:
        assert url in locs
    joined = "\n".join(locs)
    for path in LEGAL_PATHS:
        assert f"{ORIGIN}{path}" not in joined
        assert path not in locs


def test_ndltd_footer_links_are_idempotent_and_preserve_cta(client, monkeypatch):
    from app.ndltd.pages import rewrite_html

    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)

    school = client.get(f"/schools/{NTU_SID}/")
    assert school.status_code == 200
    html = school.text
    assert '<a href="/guide">使用說明</a>' in html
    assert '<a href="/pricing">價格與訂單</a>' in html
    assert '<a href="/#upload">免費健檢</a>' in html
    assert html.count('id="product-internal-links"') == 1
    assert f"https://thesis.tmfdesk.com/?school={NTU_SID}#upload" in html
    served_ld = _json_ld_payloads(html)
    raw = (REPO_PAGES / "schools" / NTU_SID / "index.html").read_text(encoding="utf-8")
    raw_ld = _json_ld_payloads(raw)
    assert served_ld == raw_ld

    once = rewrite_html(raw, "school", school_id=NTU_SID)
    twice = rewrite_html(once, "school", school_id=NTU_SID)
    assert once == twice
    assert once.count('id="product-internal-links"') == 1
    assert f"https://thesis.tmfdesk.com/?school={NTU_SID}#upload" in once
    assert _json_ld_payloads(once) == raw_ld

    overview = client.get("/schools/")
    assert overview.status_code == 200
    assert overview.text.count('id="product-internal-links"') == 1
    topic = client.get("/topics/")
    assert topic.status_code == 200
    assert topic.text.count('id="product-internal-links"') == 1
