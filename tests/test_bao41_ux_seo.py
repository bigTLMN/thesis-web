from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STYLES = ROOT / "web" / "src" / "styles.css"
APP_JSX = ROOT / "web" / "src" / "App.jsx"
INDEX_HTML = ROOT / "web" / "index.html"
MAIN_PY = ROOT / "app" / "main.py"
REPO_PAGES = ROOT / "seo_pages"
NTU_SID = "s-0ae53f54ab"
PRODUCT_NAV_RE = re.compile(
    r'<nav\s+id="product-internal-links"[^>]*>.*?</nav>',
    re.I | re.S,
)
MEDIA_OPEN_RE = re.compile(r"@media[^{]*\{", re.I)
PREVIEW_WRAP_SELECTORS = (
    ".preview-p",
    ".ai-inline-diff",
    ".queue-item-snippet",
    ".finding p",
    ".caption-issue-text",
    ".ai-compare > div",
    ".diff-toggle",
)
MISLEADING_COPY = (
    "系統會對照學校格式規定",
    "會列出格式哪裡和學校規定不同",
)
REFERENCE_RULE_COPY = "依所選的參考格式規則健檢"
NOT_OFFICIAL_COPY = "不是系所正式規定"


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _css_outside_media_queries(css: str) -> str:
    css = _strip_css_comments(css)
    parts: list[str] = []
    index = 0
    while True:
        match = MEDIA_OPEN_RE.search(css, index)
        if not match:
            parts.append(css[index:])
            break
        parts.append(css[index : match.start()])
        depth = 0
        cursor = match.end() - 1
        while cursor < len(css):
            char = css[cursor]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    cursor += 1
                    break
            cursor += 1
        index = cursor
    return "".join(parts)


def _selector_rule_bodies(css: str, selector: str) -> list[str]:
    bodies: list[str] = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selectors = [item.strip() for item in match.group(1).split(",")]
        if selector in selectors:
            bodies.append(match.group(2))
    return bodies


def _product_nav(html: str) -> str:
    matches = PRODUCT_NAV_RE.findall(html)
    assert len(matches) == 1
    return matches[0]


def test_preview_and_diff_text_wrap_outside_mobile_media_query():
    desktop_css = _css_outside_media_queries(STYLES.read_text(encoding="utf-8"))
    for selector in PREVIEW_WRAP_SELECTORS:
        bodies = _selector_rule_bodies(desktop_css, selector)
        assert bodies, selector
        joined = "\n".join(bodies)
        assert "overflow-wrap: anywhere" in joined, selector
        if selector in {".preview-p", ".ai-compare > div", ".ai-inline-diff", ".queue-item-snippet"}:
            assert "min-width: 0" in joined, selector
        assert "object-fit: cover" not in joined, selector
        assert "overflow: hidden" not in joined and "overflow-x: hidden" not in joined, selector


def test_landing_and_ssr_copy_uses_reference_rule_wording():
    sources = {
        "App.jsx": APP_JSX.read_text(encoding="utf-8"),
        "index.html": INDEX_HTML.read_text(encoding="utf-8"),
        "main.py": MAIN_PY.read_text(encoding="utf-8"),
    }
    for name, source in sources.items():
        for misleading in MISLEADING_COPY:
            assert misleading not in source, f"{name}: {misleading}"
    homepage_lead = "找出格式問題，教你在 Word 裡修改"
    homepage_rule = "參考規則，非系所正式規定"
    homepage_step = "找出字型、邊界與段落格式差異"
    for name in ("App.jsx", "index.html"):
        assert homepage_lead in sources[name], name
        assert homepage_rule in sources[name], name
        assert "參考規則" in sources[name], name
        assert "非系所正式規定" in sources[name], name
        assert homepage_step in sources[name], name
        assert "先看問題" in sources[name], name
        assert "知道怎麼改" in sources[name], name
        assert "原檔不會被覆寫" in sources[name], name
    assert REFERENCE_RULE_COPY in sources["main.py"]
    assert NOT_OFFICIAL_COPY in sources["main.py"]
    step = "上傳或試玩後，會依所選的參考格式規則健檢"
    assert step in sources["main.py"]


def test_homepage_and_guide_ssr_copy_is_honest(client):
    home = client.get("/")
    assert home.status_code == 200
    for misleading in MISLEADING_COPY:
        assert misleading not in home.text
    assert "找出格式問題，教你在 Word 裡修改" in home.text
    assert "參考規則，非系所正式規定" in home.text
    assert "參考規則" in home.text
    assert "非系所正式規定" in home.text

    guide = client.get("/guide")
    assert guide.status_code == 200
    for misleading in MISLEADING_COPY:
        assert misleading not in guide.text
    assert "上傳或試玩後，會依所選的參考格式規則健檢" in guide.text
    assert NOT_OFFICIAL_COPY in guide.text


def test_spa_nav_links_include_topics_hub():
    app_src = APP_JSX.read_text(encoding="utf-8")
    nav_block = app_src[app_src.index("const NAV_LINKS") : app_src.index("];", app_src.index("const NAV_LINKS")) + 2]
    assert '{ href: "/topics/", label: "論文主題" }' in nav_block
    schools_at = nav_block.index('{ href: "/schools/", label: "論文資料庫" }')
    topics_at = nav_block.index('{ href: "/topics/", label: "論文主題" }')
    assert abs(topics_at - schools_at) < 80
    fallback = INDEX_HTML.read_text(encoding="utf-8")
    assert '<a href="/topics/">論文主題</a>' in fallback


def test_ndltd_product_nav_links_oral_and_topics_once(client, monkeypatch):
    from app.ndltd.pages import rewrite_html

    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)

    oral = client.get("/oral")
    assert oral.status_code == 200

    pages = (
        client.get("/topics/"),
        client.get(f"/schools/{NTU_SID}/"),
        client.get("/topics/jiao-yu.html"),
    )
    for response in pages:
        assert response.status_code == 200
        nav = _product_nav(response.text)
        assert nav.count('<a href="/oral">口試練習</a>') == 1
        assert nav.count('<a href="/topics/">論文主題</a>') == 1
        assert '<a href="/guide">使用說明</a>' in nav
        assert '<a href="/pricing">價格與訂單</a>' in nav
        assert '<a href="/#upload">免費健檢</a>' in nav

    raw = (REPO_PAGES / "topics" / "index.html").read_text(encoding="utf-8")
    once = rewrite_html(raw, "topics")
    twice = rewrite_html(once, "topics")
    assert once == twice
    nav = _product_nav(once)
    assert nav.count('<a href="/oral">口試練習</a>') == 1
    assert nav.count('<a href="/topics/">論文主題</a>') == 1


def test_guide_formats_overview_link_uses_inline_flex_44px_target():
    css = _css_outside_media_queries(STYLES.read_text(encoding="utf-8"))
    bodies = _selector_rule_bodies(css, ".guide-page .landing-block-lead a")
    assert bodies, ".guide-page .landing-block-lead a"
    joined = "\n".join(bodies)
    assert "min-height: 44px" in joined
    assert "display: inline-flex" in joined or "display:inline-flex" in joined


def test_guide_css_does_not_introduce_a_global_upload_selector():
    css = _css_outside_media_queries(STYLES.read_text(encoding="utf-8"))
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selectors = [item.strip() for item in match.group(1).split(",")]
        assert "#upload" not in selectors, "新增樣式須限定於 .guide-page，不可使用全域 #upload"
    upload_card = "\n".join(_selector_rule_bodies(css, ".upload-card"))
    assert "scroll-margin-top" in upload_card, "首頁 #upload 仍須避開固定導覽列"


def test_guide_faq_focus_outline_meets_contrast_on_white():
    css = _css_outside_media_queries(STYLES.read_text(encoding="utf-8"))
    bodies = _selector_rule_bodies(css, ".guide-page .landing-faq-item summary:focus-visible")
    assert bodies
    joined = "\n".join(bodies)
    assert "#0d6e4a" in joined or "var(--brand-green-ink)" in joined
    assert "var(--brand-green)" not in joined.replace("var(--brand-green-ink)", "")


def test_guide_cta_focus_outline_meets_contrast_on_white():
    css = _css_outside_media_queries(STYLES.read_text(encoding="utf-8"))
    bodies = _selector_rule_bodies(css, ".guide-page .guide-cta .btn:focus-visible")
    assert bodies, ".guide-page .guide-cta .btn:focus-visible"
    joined = "\n".join(bodies)
    assert "#0d6e4a" in joined or "var(--brand-green-ink)" in joined
    assert "var(--brand-green)" not in joined.replace("var(--brand-green-ink)", "")
