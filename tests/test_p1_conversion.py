from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "web" / "index.html"
APP_JSX = ROOT / "web" / "src" / "App.jsx"
LANDING_JSX = ROOT / "web" / "src" / "landing" / "LandingSections.jsx"
UNLOCK_JSX = ROOT / "web" / "src" / "UnlockPanel.jsx"
SCHOOL_JS = ROOT / "web" / "src" / "schoolPreset.js"

NTU_SID = "s-0ae53f54ab"
NTU_DID = "d-ae7e4d640e"
MEIHO_SID = "s-00a7efa797"
TOPIC_SLUG = "yu-yan-mo-xing"

PRIVACY_NOTE = "上傳的論文檔案會在 7 天後由系統每日自動清除；你也可以隨時按『刪除檔案』立即刪除。原檔不會被覆寫。"
PAYMENT_NOTE = (
    "目前尚未開放線上付款，付費方案即將開放；"
    "付款方式、發票開立與退款方式會在開放付款時於本站公告。"
    "免費健檢不受影響，可直接使用。"
)

CTA_ASIDE_RE = re.compile(
    r'<aside\b[^>]*\bclass\s*=\s*["\'][^"\']*\bcta\b[^"\']*["\'][^>]*>.*?</aside>',
    re.I | re.S,
)
CTA_BTN_RE = re.compile(
    r'<a\b([^>]*)>(.*?)</a>',
    re.I | re.S,
)
BRAND_HOME_RE = re.compile(
    r'<header\b[^>]*class=["\'][^"\']*\bsite\b[^"\']*["\'][^>]*>.*?</header>',
    re.I | re.S,
)


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.canonical = ""
        self.description = ""
        self.og: dict[str, str] = {}
        self.json_ld: list[str] = []
        self._in_json_ld = False
        self._json_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {name: value or "" for name, value in attrs}
        if tag == "link" and ad.get("rel") == "canonical":
            self.canonical = ad.get("href", "")
        if tag == "meta" and ad.get("name") == "description":
            self.description = ad.get("content", "")
        if tag == "meta" and ad.get("property", "").startswith("og:"):
            self.og[ad.get("property", "")] = ad.get("content", "")
        if tag == "script" and ad.get("type") == "application/ld+json":
            self._in_json_ld = True
            self._json_chunks = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_json_ld:
            self.json_ld.append("".join(self._json_chunks))
            self._in_json_ld = False
            self._json_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_json_ld:
            self._json_chunks.append(data)


def _seo_fingerprint(html: str) -> tuple[str, str, dict[str, str], list[str], str]:
    parser = _MetaParser()
    parser.feed(html)
    title_match = re.search(r"<title>(.*?)</title>", html, re.I | re.S)
    title = title_match.group(1) if title_match else ""
    return title, parser.canonical, parser.description, parser.og, parser.json_ld


def _cta_asides(html: str) -> list[str]:
    return CTA_ASIDE_RE.findall(html)


def _cta_button(aside: str) -> tuple[str, str]:
    for attrs, text in CTA_BTN_RE.findall(aside):
        if re.search(r'\bclass\s*=\s*["\'][^"\']*\bbtn\b', attrs, re.I):
            href_match = re.search(r'\bhref\s*=\s*["\']([^"\']+)["\']', attrs, re.I)
            href = href_match.group(1) if href_match else ""
            return href, re.sub(r"\s+", " ", text).strip()
    raise AssertionError(f"CTA aside 缺少按鈕：{aside[:240]}")


@pytest.fixture()
def ndltd_pages(tmp_path_factory, monkeypatch):
    from tests.test_ndltd import _copy_pages
    from tests.conftest import TEST_DATA

    pages = TEST_DATA / "seo_pages"
    _copy_pages(pages)
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(pages))
    monkeypatch.setenv("NDLTD_DATA_DIR", str(TEST_DATA / "ndltd-data"))
    return pages


def test_homepage_raw_html_has_static_fallback_and_member_tags(client):
    home = client.get("/")
    assert home.status_code == 200
    html = home.text
    assert "論文格式健檢" in html
    assert "<h1" in html and "論文格式健檢" in html
    assert "上傳" in html
    assert "#upload" in html or 'id="upload"' in html
    assert "免費健檢" in html
    assert "NT$0" in html
    assert "NT$149" in html
    assert "NT$399" in html
    assert "單次修復" in html
    assert "論文季無限次" in html
    assert "即將開放" in html
    assert PAYMENT_NOTE in html
    assert PRIVACY_NOTE in html
    assert "/privacy" in html
    assert "/_member/member.css?v=1" in html
    assert "/_member/member.js?v=1" in html
    assert 'data-site="thesis"' in html
    assert "<title>台灣碩博士論文格式檢查｜免費核對字體、邊界與行距｜論文格式健檢</title>" in html
    assert 'rel="canonical" href="https://thesis.tmfdesk.com/"' in html
    assert 'property="og:title"' in html
    assert "application/ld+json" in html
    assert 'id="root"' in html
    assert 'id="static-fallback"' in html or "static-fallback" in html

    source = INDEX_HTML.read_text(encoding="utf-8")
    assert "/_member/member.css?v=1" in source
    assert "/_member/member.js?v=1" in source
    assert "論文格式健檢" in source
    assert PRIVACY_NOTE in source
    assert "即將開放" in source


def test_spa_routes_still_200(client):
    for path in ("/guide", "/pricing", "/oral"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert 'id="root"' in resp.text
        assert "/_member/member.js?v=1" in resp.text


def test_billing_disabled_when_provider_unset(client, monkeypatch):
    monkeypatch.delenv("PAYMENT_PROVIDER", raising=False)
    plans = client.get("/api/billing/plans")
    assert plans.status_code == 200
    body = plans.json()
    assert body.get("payments_enabled") is False
    assert body.get("plans") == []
    assert "目前尚未開放付款" in (body.get("message") or "")

    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 503


def test_ndltd_school_and_department_cta_are_school_specific(client, ndltd_pages):
    school = client.get(f"/schools/{NTU_SID}/")
    assert school.status_code == 200
    asides = _cta_asides(school.text)
    assert len(asides) == 1
    href, label = _cta_button(asides[0])
    assert href == f"https://thesis.tmfdesk.com/?school={NTU_SID}#upload"
    assert "國立臺灣大學" in label
    assert "免費" in label

    brand = BRAND_HOME_RE.search(school.text)
    assert brand is not None
    assert 'href="https://thesis.tmfdesk.com/"' in brand.group(0)
    assert "論文格式健檢" in brand.group(0)

    dept = client.get(f"/schools/{NTU_SID}/{NTU_DID}/")
    assert dept.status_code == 200
    dept_asides = _cta_asides(dept.text)
    assert len(dept_asides) == 1
    dept_href, dept_label = _cta_button(dept_asides[0])
    assert dept_href == f"https://thesis.tmfdesk.com/?school={NTU_SID}#upload"
    assert "國立臺灣大學" in dept_label

    meiho = client.get(f"/schools/{MEIHO_SID}/")
    if meiho.status_code == 200:
        meiho_asides = _cta_asides(meiho.text)
        assert len(meiho_asides) == 1
        meiho_href, meiho_label = _cta_button(meiho_asides[0])
        assert meiho_href == f"https://thesis.tmfdesk.com/?school={MEIHO_SID}#upload"
        assert "美和科技大學" in meiho_label


def test_ndltd_overview_and_topic_cta_go_to_upload(client, ndltd_pages):
    for path in ("/schools/", "/topics/", f"/topics/{TOPIC_SLUG}.html"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        asides = _cta_asides(resp.text)
        assert len(asides) == 1, path
        href, label = _cta_button(asides[0])
        assert href in {
            "https://thesis.tmfdesk.com/#upload",
            "https://thesis.tmfdesk.com/?#upload",
        }, (path, href)
        assert "免費" in label
        brand = BRAND_HOME_RE.search(resp.text)
        if brand:
            assert 'href="https://thesis.tmfdesk.com/"' in brand.group(0)


def test_ndltd_seo_tags_unchanged_after_cta_rewrite(client, ndltd_pages):
    samples = [
        ("/schools/", ndltd_pages / "index.html", "https://thesis.tmfdesk.com/schools/"),
        (
            f"/schools/{NTU_SID}/",
            ndltd_pages / "schools" / NTU_SID / "index.html",
            f"https://thesis.tmfdesk.com/schools/{NTU_SID}/",
        ),
        (
            f"/schools/{NTU_SID}/{NTU_DID}/",
            ndltd_pages / "schools" / NTU_SID / NTU_DID / "index.html",
            f"https://thesis.tmfdesk.com/schools/{NTU_SID}/{NTU_DID}/",
        ),
        ("/topics/", ndltd_pages / "topics" / "index.html", "https://thesis.tmfdesk.com/topics/"),
        (
            f"/topics/{TOPIC_SLUG}.html",
            ndltd_pages / "topics" / f"{TOPIC_SLUG}.html",
            f"https://thesis.tmfdesk.com/topics/{TOPIC_SLUG}.html",
        ),
    ]
    for path, source, canonical in samples:
        raw = source.read_text(encoding="utf-8")
        served = client.get(path)
        assert served.status_code == 200, path
        # rewrite_html 既有行為會把 topics/index.html 收成 topics/，JSON-LD 也可能含此字串。
        raw_fp = _seo_fingerprint(raw.replace("topics/index.html", "topics/"))
        served_fp = _seo_fingerprint(served.text)
        # /topics/ 在 P2 會把「前 100 大」改成實際 canonical 主題數，其餘 SEO 識別仍須保留。
        if path != "/topics/":
            assert served_fp[0] == raw_fp[0], path
            assert served_fp[2] == raw_fp[2], path
            for key in ("og:title", "og:description", "og:type"):
                if key in raw_fp[3]:
                    assert served_fp[3].get(key) == raw_fp[3][key], (path, key)
            assert served_fp[4] == raw_fp[4], path
        else:
            assert served_fp[0]
            assert served_fp[2]
            assert served_fp[4]
            assert "topics/index.html" not in served.text
        assert served_fp[1] == canonical, path
        if "og:url" in raw_fp[3]:
            assert served_fp[3].get("og:url") in {raw_fp[3]["og:url"], canonical}, path
        if "og:type" in raw_fp[3]:
            assert served_fp[3].get("og:type") == raw_fp[3]["og:type"], path
        assert "?school=" not in "".join(served_fp[4])

    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Sitemap: https://thesis.tmfdesk.com/sitemap.xml" in robots.text
    assert "Sitemap: https://thesis.tmfdesk.com/sitemap-ndltd-index.xml" in robots.text
    sitemap = client.get("/sitemap-ndltd-index.xml")
    assert sitemap.status_code == 200


def test_ndltd_cta_rewrite_never_raises_on_broken_html():
    from app.ndltd.pages import rewrite_html

    broken = "<html><body><aside class='cta'><a class='btn' href='https://thesis.tmfdesk.com/'>前往免費論文格式健檢</a></aside>免費 格式健檢</body></html>"
    rewritten = rewrite_html(broken, "school", school_id="s-deadbeef01")
    assert "aside" in rewritten
    assert rewrite_html("<html></html>", "topic") is not None


def test_school_name_map_api_is_cached_and_resolves_ntu(client, ndltd_pages):
    first = client.get("/api/ndltd/school-names")
    assert first.status_code == 200, first.text
    payload = first.json()
    schools = payload.get("schools") or payload
    assert schools.get(NTU_SID) == "國立臺灣大學"
    second = client.get("/api/ndltd/school-names")
    assert second.status_code == 200
    assert (second.json().get("schools") or second.json()).get(NTU_SID) == "國立臺灣大學"


def test_frontend_reads_school_query_and_coming_soon_copy():
    app_src = APP_JSX.read_text(encoding="utf-8")
    landing_src = LANDING_JSX.read_text(encoding="utf-8")
    unlock_src = UNLOCK_JSX.read_text(encoding="utf-8")
    school_src = SCHOOL_JS.read_text(encoding="utf-8")
    combined = "\n".join([app_src, landing_src, unlock_src, school_src])

    assert "school" in combined
    assert "URLSearchParams" in combined or "searchParams" in combined or "?school" in combined
    assert "readSchoolQuery" in app_src
    assert "ntu-thesis" in combined
    assert "即將開放" in combined
    assert "paymentsEnabled" in combined
    assert re.search(r"paymentsEnabled.*=.*useState\(\s*false\s*\)", app_src)
    assert PRIVACY_NOTE in combined or PRIVACY_NOTE in INDEX_HTML.read_text(encoding="utf-8")
    assert "if (boot) {\n    return (" not in app_src
    assert "static-fallback" in INDEX_HTML.read_text(encoding="utf-8") or "static-fallback" in app_src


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


def _boot_effect(src: str) -> str:
    marker = 'api("/api/session")'
    start = src.index(marker)
    end = src.index("}, []);", start)
    return src[start:end]


def _page_block(src: str, page_expr: str) -> str:
    start = src.index(page_expr)
    next_markers = [
        src.find('{!job && page === "', start + len(page_expr)),
        src.find("{!job && page === '", start + len(page_expr)),
        src.find(") : job ?", start + len(page_expr)),
    ]
    ends = [pos for pos in next_markers if pos != -1]
    end = min(ends) if ends else len(src)
    return src[start:end]


def _marks_user_profile_choice(body: str) -> bool:
    return "urlProfileAppliedRef.current = true" in body or "markUserProfileChoice(" in body


def test_user_profile_change_blocks_late_school_query_preset():
    src = APP_JSX.read_text(encoding="utf-8")
    apply_body = _function_body(src, "applySchoolQuery")
    change_body = _function_body(src, "onProfileChange")
    save_body = _function_body(src, "saveProfile")
    open_body = _function_body(src, "openJob")

    assert "urlProfileAppliedRef.current" in apply_body
    assert _marks_user_profile_choice(change_body)
    assert _marks_user_profile_choice(save_body)
    assert _marks_user_profile_choice(open_body)

    await_at = apply_body.find("await ")
    set_profile_at = apply_body.rfind("setProfileId(")
    assert set_profile_at != -1
    if await_at != -1 and await_at < set_profile_at:
        after_await = apply_body[await_at:set_profile_at]
        assert "urlProfileAppliedRef.current" in after_await


def test_boot_applies_school_query_when_other_requests_fail():
    src = APP_JSX.read_text(encoding="utf-8")
    effect = _boot_effect(src)
    apply_body = _function_body(src, "applySchoolQuery")

    assert "refreshProfiles" in effect
    assert "applySchoolQuery" in effect
    naked_gate = re.search(
        r"await Promise\.all\(\[[^\]]*refreshJobs[^\]]*\]\)\s*;\s*await applySchoolQuery",
        effect,
        re.S,
    )
    assert naked_gate is None, "Promise.all 失敗不可跳過 applySchoolQuery"
    isolated = (
        "Promise.allSettled" in effect
        or "finally" in effect
        or re.search(r"Promise\.all\([\s\S]*?\)\s*\.catch\(", effect)
        or (
            "Promise.all" in effect
            and effect.find("applySchoolQuery") > effect.find("Promise.all")
            and ".catch" in effect[effect.find("Promise.all") : effect.find("applySchoolQuery")]
        )
        or all(
            f"{name}().catch" in effect or f"{name}().catch(" in effect
            for name in ("refreshJobs", "refreshAiStatus", "refreshBilling", "restoreBillingOrders")
        )
    )
    assert isolated, "applySchoolQuery 需獨立於其他 boot 請求失敗"

    refresh_at = effect.find("refreshProfiles")
    apply_at = effect.find("applySchoolQuery")
    assert refresh_at != -1 and apply_at != -1 and refresh_at < apply_at
    assert "school-names" in apply_body
    assert "catch" in apply_body


def test_mock_pay_hidden_when_payments_disabled():
    app_src = APP_JSX.read_text(encoding="utf-8")
    unlock_src = UNLOCK_JSX.read_text(encoding="utf-8")
    pricing = _page_block(app_src, '{!job && page === "pricing"')

    show_mock = re.search(r"const showMockPay\s*=\s*([^;]+);", unlock_src)
    assert show_mock is not None
    assert "paymentsEnabled" in show_mock.group(1)
    assert "pendingOrder" in show_mock.group(1)

    mock_at = pricing.index("模擬付款")
    window = pricing[max(0, mock_at - 420) : mock_at]
    assert "paymentsEnabled" in window
    assert "pendingOrder" in window
    assert "即將開放" in LANDING_JSX.read_text(encoding="utf-8")
    assert "即將開放" in unlock_src


def test_homepage_shows_mock_pay_when_payments_enabled():
    app_src = APP_JSX.read_text(encoding="utf-8")
    home = _page_block(app_src, '{!job && page === "home"')
    assert "模擬付款" in home
    mock_at = home.index("模擬付款")
    window = home[max(0, mock_at - 420) : mock_at + 80]
    assert "paymentsEnabled" in window
    assert "pendingOrder" in window
    assert "mock" in window
    assert "mockPay" in home
