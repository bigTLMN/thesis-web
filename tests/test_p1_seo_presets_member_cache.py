from __future__ import annotations

import asyncio
import hashlib
import html as html_lib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pytest
from starlette.requests import Request

from app import member_proxy, school_preset
from app.engine.profile import load_builtin
from app.ndltd import pages as ndltd_pages

ROOT = Path(__file__).resolve().parent.parent
REPO_PAGES = ROOT / "seo_pages"
INDEX_HTML = ROOT / "web" / "index.html"
APP_JSX = ROOT / "web" / "src" / "App.jsx"
SCHOOL_JS = ROOT / "web" / "src" / "schoolPreset.js"

PRESET_SCHOOLS = {
    "s-0ae53f54ab": ("國立臺灣大學", "ntu-thesis"),
    "s-bcbb1baeb5": ("國立清華大學", "nthu-thesis"),
    "s-49e723ff7d": ("國立陽明交通大學", "nycu-thesis"),
    "s-3e8543a46f": ("國立成功大學", "ncku-thesis"),
    "s-cfc3a11013": ("國立政治大學", "nccu-thesis"),
    "s-d5682a8e7a": ("國立中興大學", "nchu-thesis"),
    "s-469ca9522e": ("國立中山大學", "nsysu-thesis"),
    "s-4839488f8f": ("國立中央大學", "ncu-thesis"),
    "s-303332e232": ("國立中正大學", "ccu-thesis"),
    "s-4ff7672c96": ("國立臺灣師範大學", "ntnu-thesis"),
    "s-8913280648": ("國立臺灣科技大學", "ntust-thesis"),
    "s-3ab6d1b578": ("國立臺北科技大學", "ntut-thesis"),
}
SCHOOL_URLS_SHA256 = "8e2534658872f2f38561e24b19ac61b7b01e6adb75a8e29c87e749f081c2e596"
SECTION_RE = re.compile(r'<section id="school-format-preset".*?</section>', re.S)


def _titles(html: str) -> tuple[str, str, str]:
    title = re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    og = re.search(r'<meta property="og:title" content="([^"]*)"', html).group(1)
    tw = re.search(r'<meta name="twitter:title" content="([^"]*)"', html).group(1)
    return title, og, tw


@pytest.fixture()
def repo_pages(monkeypatch):
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    ndltd_pages.clear_page_caches()
    ndltd_pages.clear_sitemap_cache()
    yield REPO_PAGES
    ndltd_pages.clear_page_caches()
    ndltd_pages.clear_sitemap_cache()


def test_homepage_title_expanded_with_keywords(client):
    for html in (INDEX_HTML.read_text(encoding="utf-8"), client.get("/").text):
        title, og, tw = _titles(html)
        assert title == og == tw
        assert 30 <= len(title) <= 40
        for keyword in ("台灣", "碩博士", "論文格式檢查", "字體", "邊界", "行距", "論文格式健檢"):
            assert keyword in title, keyword


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/guide", "使用說明｜論文格式健檢"),
        ("/pricing", "價格與訂單｜論文格式健檢"),
        ("/oral", "口試練習｜論文格式健檢"),
    ],
)
def test_spa_subpage_titles_unchanged(client, path, expected):
    assert _titles(client.get(path).text) == (expected, expected, expected)


def test_other_subpage_suffixes_unchanged(client, repo_pages):
    home_title = _titles(client.get("/").text)[0]
    for path in ("/about", "/privacy", "/terms", "/schools/", "/topics/", "/schools/s-0ae53f54ab/"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        title = re.search(r"<title>(.*?)</title>", resp.text, re.S).group(1)
        assert title.endswith("｜論文格式健檢"), (path, title)
        assert home_title not in resp.text, path
    missing = client.get("/no-such-page", headers={"Accept": "text/html"})
    assert "<title>找不到頁面｜論文格式健檢</title>" in missing.text


def test_preset_mapping_matches_repo_profiles_and_frontend():
    repo_ids = {p.stem for p in (ROOT / "profiles").glob("*.json")} - {"tw-thesis-default"}
    assert set(school_preset.SCHOOL_PRESET_BY_NAME.values()) == repo_ids
    assert len(repo_ids) == 12
    block = re.search(r"SCHOOL_PROFILE_BY_NAME = \{(.*?)\}", SCHOOL_JS.read_text(encoding="utf-8"), re.S).group(1)
    frontend = dict(re.findall(r'(\S+): "([^"]+)"', block))
    assert frontend == school_preset.SCHOOL_PRESET_BY_NAME


@pytest.mark.parametrize(("sid", "info"), sorted(PRESET_SCHOOLS.items()))
def test_preset_school_page_renders_real_specs(client, repo_pages, sid, info):
    school, preset_id = info
    resp = client.get(f"/schools/{sid}/")
    assert resp.status_code == 200
    sections = SECTION_RE.findall(resp.text)
    assert len(sections) == 1
    section = html_lib.unescape(sections[0])
    profile = load_builtin(preset_id)
    assert f'data-preset="{preset_id}"' in section
    assert school in resp.text
    assert f'href="/?preset={preset_id}#upload"' in section
    assert "僅供參考，請依系所規定調整" in section

    specs = dict(re.findall(r'data-spec="([^"]+)".*?<dd>([^<]*)</dd>', section, flags=re.S))
    page, body = profile["page"], profile["body"]
    assert specs["paper"] == page["paper"]
    margin_keys = ("margin_top_mm", "margin_bottom_mm", "margin_left_mm", "margin_right_mm")
    merged = re.fullmatch(r"四邊 ([0-9.]+) 公分", specs["margins"])
    if merged:
        value = merged.group(1)
        for key in margin_keys:
            assert abs(float(value) * 10 - page[key]) < 1e-9
    else:
        for label, key in (("上", "margin_top_mm"), ("下", "margin_bottom_mm"), ("左", "margin_left_mm"), ("右", "margin_right_mm")):
            value = re.search(rf"{label} ([0-9.]+) 公分", specs["margins"]).group(1)
            assert abs(float(value) * 10 - page[key]) < 1e-9
    assert profile["fonts"]["eastAsia"] in specs["fonts"]
    assert profile["fonts"]["ascii"] in specs["fonts"]
    assert float(specs["body-size"].split()[0]) == body["size_pt"]
    assert float(specs["line-spacing"].split()[0]) == body["line_spacing"]
    for heading in profile["headings"]:
        assert f"第 {heading['level']} 層 {heading['size_pt']} pt" in specs["headings"]

    raw = (repo_pages / "schools" / sid / "index.html").read_text(encoding="utf-8")
    once = ndltd_pages.rewrite_html(raw, "school", school_id=sid)
    assert ndltd_pages.rewrite_html(once, "school", school_id=sid) == once


def test_preset_section_follows_profile_source(monkeypatch):
    changed = load_builtin("ntu-thesis")
    changed["page"]["margin_top_mm"] = 33
    changed["body"]["line_spacing"] = 1.25
    monkeypatch.setattr(school_preset, "load_builtin", lambda _pid: changed)
    html = school_preset.render_school_preset("國立臺灣大學")
    assert "上 3.3 公分" in html
    assert "1.25 倍行距" in html


def test_missing_profile_renders_nothing(monkeypatch):
    def boom(_pid):
        raise FileNotFoundError

    monkeypatch.setattr(school_preset, "load_builtin", boom)
    assert school_preset.render_school_preset("國立臺灣大學") == ""


def test_non_preset_pages_have_no_preset_and_urls_untouched(client, repo_pages):
    locs = re.findall(r"<loc>(.*?)</loc>", client.get("/sitemap-schools.xml").text)
    assert len(locs) == 344
    assert hashlib.sha256("\n".join(locs).encode()).hexdigest() == SCHOOL_URLS_SHA256
    with_preset = set()
    for loc in locs:
        path = urlparse(loc).path
        resp = client.get(path, follow_redirects=False)
        assert resp.status_code == 200, path
        if 'id="school-format-preset"' in resp.text or "?preset=" in resp.text:
            with_preset.add(path)
    assert with_preset == {f"/schools/{sid}/" for sid in PRESET_SCHOOLS}


def test_checker_preselects_preset_from_query():
    if shutil.which("node") is None:
        pytest.skip("需要 node")
    app_src = APP_JSX.read_text(encoding="utf-8")
    start = app_src.index("async function applySchoolQuery(")
    end = app_src.index("async function refreshJobs(", start)
    apply_body = app_src[start:end]
    ids = [pid for _name, pid in PRESET_SCHOOLS.values()]
    script = f"""
import {{ readPresetQuery, readSchoolQuery, resolvePresetQuery, resolveSchoolPreset }} from {json.dumps(SCHOOL_JS.as_uri())};
async function run(search, userChose = false) {{
  globalThis.window = {{ location: {{ search }} }};
  const urlProfileAppliedRef = {{ current: userChose }};
  const out = {{ profileId: "tw-thesis-default", hint: "", fetched: 0 }};
  const setProfileId = (v) => {{ out.profileId = v; }};
  const setSchoolHint = (v) => {{ out.hint = v; }};
  const api = async () => {{ out.fetched += 1; return {{ schools: {{ "s-0ae53f54ab": "國立臺灣大學" }} }}; }};
  {apply_body}
  await applySchoolQuery([]);
  return out;
}}
const ids = {json.dumps(ids)};
const results = {{}};
for (const id of ids) results[id] = await run("?preset=" + id);
results.unknown = await run("?preset=fake-thesis");
results.user = await run("?preset=ntu-thesis", true);
results.school = await run("?school=s-0ae53f54ab");
console.log(JSON.stringify(results));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    for pid in ids:
        assert got[pid]["profileId"] == pid
        assert load_builtin(pid)["name"] in got[pid]["hint"]
        assert got[pid]["fetched"] == 0
    assert got["unknown"]["profileId"] == "tw-thesis-default"
    assert got["user"]["profileId"] == "tw-thesis-default"
    assert got["school"]["profileId"] == "ntu-thesis"


# ---- /_member/ 靜態資源快取 ----

JS_HEADERS = {"content-type": "application/javascript; charset=utf-8", "cache-control": "public, max-age=300"}
CSS_HEADERS = {"content-type": "text/css; charset=utf-8", "cache-control": "public, max-age=300"}


@pytest.fixture()
def upstream(monkeypatch):
    state = {"requests": [], "handler": None}

    def default(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/_member/member.css":
            return httpx.Response(200, content=b"body{}", headers=CSS_HEADERS)
        return httpx.Response(200, content=b"window.TMFMember={}", headers=JS_HEADERS)

    def transport(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        return (state["handler"] or default)(request)

    monkeypatch.setattr(
        member_proxy,
        "create_member_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(transport), follow_redirects=False),
    )
    return state


@pytest.mark.parametrize("asset", ["member.js", "member.css"])
def test_static_member_asset_cached(client, upstream, asset):
    url = f"/_member/{asset}?v=1"
    first = client.get(url, headers={"Cookie": "tmf_member=secret", "X-TMF-CSRF": "tok"})
    started = time.perf_counter()
    second = client.get(url)
    elapsed = time.perf_counter() - started
    assert len(upstream["requests"]) == 1
    assert first.status_code == second.status_code == 200
    assert first.content == second.content
    assert elapsed < 0.5
    sent = upstream["requests"][0]
    assert sent.method == "GET"
    for header in ("cookie", "authorization", "x-tmf-csrf", "x-csrf-token", "referer", "origin"):
        assert header not in sent.headers
    assert sent.headers["x-tmf-site"] == "thesis"
    for resp in (first, second):
        assert resp.headers["cache-control"] == member_proxy.STATIC_MEMBER_CACHE_CONTROL
        assert resp.headers["etag"]
        assert resp.headers["x-robots-tag"] == "noindex, nofollow"
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert "set-cookie" not in resp.headers

    head = client.head(url)
    assert head.status_code == 200 and head.content == b""
    assert head.headers["content-length"] == str(len(first.content))
    not_modified = client.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert not_modified.status_code == 304
    assert not_modified.headers["cache-control"] == member_proxy.STATIC_MEMBER_CACHE_CONTROL
    assert len(upstream["requests"]) == 1


@pytest.mark.parametrize(
    "path",
    [
        "/_member/me",
        "/_member/session",
        "/_member/login",
        "/_member/logout",
        "/_member/callback",
        "/_member/billing",
        "/_member/api/me",
        "/_member/other.js",
        "/_member/member.js/",
        "/_member/member.js?token=abc",
        "/member/member.js",
        "/api/auth/me",
    ],
)
def test_non_allowlisted_paths_never_cached(client, upstream, path):
    for _ in range(2):
        resp = client.get(path)
        assert resp.headers["cache-control"] == "no-store", path
        assert "etag" not in resp.headers
    assert len(upstream["requests"]) == 2


@pytest.mark.parametrize(
    ("status", "extra"),
    [
        (200, [("set-cookie", "tmf_member=abc; Path=/")]),
        (200, [("cache-control", "private")]),
        (200, [("cache-control", "no-store")]),
        (200, [("cache-control", "public, no-cache")]),
        (200, [("cache-control", "public, private")]),
        (200, [("cache-control", "public, max-age=0")]),
        (200, [("cache-control", "max-age=300")]),
        (200, [("vary", "Cookie")]),
        (200, [("vary", "Authorization")]),
        (200, [("vary", "*")]),
        (200, [("content-type", "application/json")]),
        (200, [("content-type", "text/html")]),
        (204, []),
        (302, [("location", "/member/login")]),
        (404, []),
        (500, []),
    ],
)
def test_unsafe_static_responses_never_cached(client, upstream, status, extra):
    def handler(_request):
        headers = dict(JS_HEADERS)
        for name, value in extra:
            headers[name] = value
        body = b"" if status == 204 else b"window.TMFMember={}"
        return httpx.Response(status, content=body, headers=headers)

    upstream["handler"] = handler
    for _ in range(2):
        resp = client.get("/_member/member.js?v=1", follow_redirects=False)
        assert resp.status_code == status
        assert resp.headers["cache-control"] == "no-store"
        assert "etag" not in resp.headers
        assert "set-cookie" not in resp.headers
    assert len(upstream["requests"]) == 2
    assert not member_proxy._static_cache


def test_post_and_authorization_bypass_cache(client, upstream):
    assert client.post("/_member/member.js").status_code in {404, 405}
    assert upstream["requests"] == []

    def make(method: str) -> Request:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        scope = {
            "type": "http",
            "method": method,
            "path": "/_member/member.js",
            "raw_path": b"/_member/member.js",
            "query_string": b"",
            "headers": [],
        }
        return Request(scope, receive)

    for method in ("POST", "PUT", "DELETE"):
        resp = asyncio.run(member_proxy.proxy_to_member_service(make(method)))
        assert resp.headers["cache-control"] == "no-store"
        assert upstream["requests"][-1].method == method
    assert len(upstream["requests"]) == 3

    for _ in range(2):
        resp = client.get("/_member/member.js", headers={"Authorization": "Bearer x"})
        assert resp.headers["cache-control"] == "no-store"
    assert len(upstream["requests"]) == 5
    assert not member_proxy._static_cache


def test_static_cache_ttl_and_bounds(client, upstream, monkeypatch):
    client.get("/_member/member.js?v=1")
    real = time.monotonic
    monkeypatch.setattr(member_proxy.time, "monotonic", lambda: real() + member_proxy.STATIC_MEMBER_TTL_SECONDS + 1)
    client.get("/_member/member.js?v=1")
    assert len(upstream["requests"]) == 2
    monkeypatch.setattr(member_proxy.time, "monotonic", real)

    member_proxy.clear_static_member_cache()
    for i in range(member_proxy.STATIC_MEMBER_MAX_ENTRIES + 4):
        client.get(f"/_member/member.js?v={i}")
    assert len(member_proxy._static_cache) == member_proxy.STATIC_MEMBER_MAX_ENTRIES

    member_proxy.clear_static_member_cache()
    monkeypatch.setattr(member_proxy, "STATIC_MEMBER_MAX_TOTAL_BYTES", 40)
    for i in range(4):
        client.get(f"/_member/member.js?v={i}")
    assert sum(len(e.body) for e in member_proxy._static_cache.values()) <= 40


def test_oversized_static_asset_not_cached(client, upstream):
    big = b"a" * (member_proxy.STATIC_MEMBER_MAX_ENTRY_BYTES + 1)
    upstream["handler"] = lambda _r: httpx.Response(200, content=big, headers=JS_HEADERS)
    resp = client.get("/_member/member.js")
    assert resp.headers["cache-control"] == "no-store"
    assert not member_proxy._static_cache


def test_static_upstream_error_is_no_store(client, upstream):
    def handler(request):
        raise httpx.ConnectError("down", request=request)

    upstream["handler"] = handler
    resp = client.get("/_member/member.js")
    assert resp.status_code == 502
    assert resp.headers["cache-control"] == "no-store"
