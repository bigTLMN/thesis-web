from __future__ import annotations

import re

HEADER_RE = re.compile(r"<header\b[^>]*>.*?</header>", re.I | re.S)
MAIN_RE = re.compile(r"<main\b[^>]*>.*?</main>", re.I | re.S)
SVG_RE = re.compile(r"<svg\b[^>]*>.*?</svg>", re.I | re.S)
H1_RE = re.compile(r"<h1\b[^>]*>.*?</h1>", re.I | re.S)
H2_RE = re.compile(r"<h2\b[^>]*>.*?</h2>", re.I | re.S)
SIMPLIFIED_MARKERS = (
    "服务条款",
    "条款更新",
    "首页",
    "说明",
    "检查",
    "责任范围",
)
REQUIRED_HEADINGS = ("服務內容", "使用限制", "責任範圍", "條款更新")
REQUIRED_LEGAL_MARKERS = (
    "使用本站即表示你了解以下說明",
    "不能取代學校或系所的正式規定",
    "你可以上傳 Word 檔",
    "請只上傳你有權使用的檔案",
    "請勿利用本站干擾服務",
    "自動檢查可能漏判或誤判",
    "本站依現況提供服務",
    "需由使用者自行確認",
    "本站可能更新本頁說明",
    "更新後繼續使用",
)


def _terms_html(client) -> str:
    response = client.get("/terms")
    assert response.status_code == 200
    return response.text


def _compact(html: str) -> str:
    return html.replace(" ", "").replace("\n", "")


def _visible_text(html: str) -> str:
    stripped = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    stripped = re.sub(r"<style\b[^>]*>.*?</style>", "", stripped, flags=re.I | re.S)
    return re.sub(r"<[^>]+>", "", stripped)


def _relative_luminance(hex_color: str) -> float:
    raw = hex_color.lstrip("#")
    channels = [int(raw[i : i + 2], 16) / 255 for i in (0, 2, 4)]

    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(channel) for channel in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(foreground: str, background: str) -> float:
    lighter = max(_relative_luminance(foreground), _relative_luminance(background))
    darker = min(_relative_luminance(foreground), _relative_luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def _svg_size(tag: str) -> tuple[str | None, str | None]:
    width = re.search(r'(?<![\w-])width="(\d+)"', tag)
    height = re.search(r'(?<![\w-])height="(\d+)"', tag)
    return (width.group(1) if width else None, height.group(1) if height else None)


def test_terms_skip_link_is_fully_hidden_until_focused(client):
    html = _terms_html(client)
    assert "跳至主要內容" in html
    compact = _compact(html)
    peeking = "top:-48px" in compact and "padding:8px14px" in compact
    assert not peeking
    hidden = (
        "translateY(-" in compact
        or "clip:" in compact
        or "clip-path:" in compact
        or "top:-100" in compact
        or "left:-999" in compact
    )
    assert hidden
    assert ".skip-link:focus" in html or ".skip-link:focus-visible" in html


def test_terms_brand_links_home_and_nav_marks_current_page(client):
    html = _terms_html(client)
    header = HEADER_RE.search(html)
    assert header is not None
    block = header.group(0)
    brand = re.search(r'<a\b[^>]*href=["\']/(?:["\']|#)[^>]*>.*?論文格式健檢.*?</a>', block, flags=re.I | re.S)
    assert brand is not None
    assert "回首頁" in block
    assert "關於本站" in block
    assert "隱私權說明" in block
    assert "服務條款" in block
    assert "論文資料庫" in block
    current = re.search(
        r'<a\b[^>]*href=["\']/terms["\'][^>]*aria-current=["\']page["\'][^>]*>|'
        r'<a\b[^>]*aria-current=["\']page["\'][^>]*href=["\']/terms["\'][^>]*>',
        block,
        flags=re.I,
    )
    assert current is not None
    compact = _compact(html)
    assert "min-height:44px" in compact
    assert "min-width:44px" in compact
    assert 'aria-label="主要導覽"' in block
    assert 'aria-label="頁尾導覽"' not in block


def test_terms_title_and_section_headings_have_22px_inline_svg(client):
    html = _terms_html(client)
    main = MAIN_RE.search(html)
    assert main is not None
    block = main.group(0)
    h1 = H1_RE.search(block)
    assert h1 is not None
    h1_svg = SVG_RE.search(h1.group(0))
    assert h1_svg is not None
    assert _svg_size(h1_svg.group(0)) == ("22", "22")
    assert 'aria-hidden="true"' in h1_svg.group(0)
    assert "服務條款" in re.sub(r"<[^>]+>", "", h1.group(0))
    headings = H2_RE.findall(block)
    assert len(headings) >= 4
    visible_headings = [re.sub(r"<[^>]+>", "", heading).strip() for heading in headings]
    for required in REQUIRED_HEADINGS:
        assert required in visible_headings
    for heading in headings:
        svg = SVG_RE.search(heading)
        assert svg is not None
        assert _svg_size(svg.group(0)) == ("22", "22")
        assert 'aria-hidden="true"' in svg.group(0)
    compact = _compact(html).lower()
    has_divider = (
        "border-top:1px" in compact
        or "border-bottom:1px" in compact
        or "<hr" in html.lower()
    )
    assert has_divider
    assert "feature-card" not in html
    assert "box-shadow" not in compact


def test_terms_keeps_legal_meaning_and_required_clauses(client):
    html = _terms_html(client)
    visible = _visible_text(html)
    for marker in REQUIRED_LEGAL_MARKERS:
        assert marker in html or marker in visible
    for heading in REQUIRED_HEADINGS:
        assert heading in visible
    assert "privacy-chip" not in html
    intro_match = re.search(r"<h1\b[^>]*>.*?</h1>(.*?)<h2", html, flags=re.I | re.S)
    assert intro_match is not None
    intro_text = re.sub(r"<[^>]+>", "", intro_match.group(1))
    intro_text = re.sub(r"\s+", "", intro_text)
    assert 12 <= len(intro_text) <= 90
    assert "了解以下說明" in intro_text or "服務條款" in visible


def test_terms_mobile_type_contrast_and_traditional_chinese(client):
    html = _terms_html(client)
    compact = _compact(html).lower()
    assert "font-size:16px" in compact
    assert "line-height:1.7" in compact
    padding_ok = (
        "padding:016px" in compact
        or "padding:020px" in compact
        or "0 16px" in html
        or "0 20px" in html
        or "padding-left:16px" in compact
        or "padding-left:20px" in compact
        or "padding:16px" in compact
        or "padding:20px" in compact
    )
    assert padding_ok
    assert "max-width:760px" in compact
    assert "#3a3a3c" in compact or "#334155" in compact
    body_color = "#3A3A3C" if "#3a3a3c" in compact else "#334155"
    assert _contrast_ratio(body_color, "#FFFFFF") >= 4.5
    assert _contrast_ratio("#0A0A0A", "#FFFFFF") >= 4.5
    assert "overflow-x:hidden" in compact or "overflow-x:clip" in compact
    assert 'lang="zh-Hant"' in html or 'lang="zh-TW"' in html or 'lang="zh-Hant-TW"' in html
    visible = _visible_text(html)
    for marker in SIMPLIFIED_MARKERS:
        assert marker not in visible
    assert "服務條款" in visible
    assert "使用限制" in visible


def test_terms_mobile_layout_at_390px(client, app):
    import socket
    import threading
    import time

    import uvicorn
    from playwright.sync_api import sync_playwright

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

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
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            try:
                page.goto(f"http://127.0.0.1:{port}/terms", wait_until="networkidle")
                overflow = page.evaluate(
                    "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
                )
                assert overflow is False
                body_size = page.locator("body").evaluate("el => getComputedStyle(el).fontSize")
                assert body_size == "16px"
                line_height = page.locator("body").evaluate("el => getComputedStyle(el).lineHeight")
                assert line_height in {"27.2px", "1.7"}
                main_padding = page.locator("main").evaluate(
                    "el => parseFloat(getComputedStyle(el).paddingLeft)"
                )
                assert 16 <= main_padding <= 20
                skip_box = page.locator(".skip-link").bounding_box()
                assert skip_box is not None
                assert skip_box["y"] + skip_box["height"] <= 0
                brand = page.locator("header a[href='/']").first
                brand_box = brand.bounding_box()
                assert brand_box is not None
                assert brand_box["height"] >= 44
                nav_links = page.locator("header nav a")
                assert nav_links.count() >= 4
                for index in range(nav_links.count()):
                    box = nav_links.nth(index).bounding_box()
                    assert box is not None
                    assert box["height"] >= 44
                    assert box["width"] >= 44
                current = page.locator("header nav a[aria-current='page']")
                assert current.count() == 1
                assert "服務條款" in current.inner_text()
                heading_icons = page.locator("main h1 svg, main h2 svg")
                assert heading_icons.count() >= 5
                for index in range(heading_icons.count()):
                    box = heading_icons.nth(index).bounding_box()
                    assert box is not None
                    assert abs(box["width"] - 22) < 1
                    assert abs(box["height"] - 22) < 1
                page.keyboard.press("Tab")
                focused = page.evaluate("() => document.activeElement && document.activeElement.className")
                assert focused
            finally:
                browser.close()

            browser = playwright.chromium.launch()
            desktop = browser.new_page(viewport={"width": 1280, "height": 800})
            try:
                desktop.goto(f"http://127.0.0.1:{port}/terms", wait_until="networkidle")
                main_width = desktop.locator("main").evaluate(
                    "el => parseFloat(getComputedStyle(el).maxWidth)"
                )
                assert 720 <= main_width <= 800
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
