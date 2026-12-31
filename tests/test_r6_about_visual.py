from __future__ import annotations

import re

HEADER_RE = re.compile(r"<header\b[^>]*>.*?</header>", re.I | re.S)
FOOTER_RE = re.compile(r"<footer\b[^>]*>.*?</footer>", re.I | re.S)
MAIN_RE = re.compile(r"<main\b[^>]*>.*?</main>", re.I | re.S)
CARD_RE = re.compile(
    r'<(?:article|a|div)\b[^>]*class="[^"]*\bfeature-card\b[^"]*"[^>]*>.*?</(?:article|a|div)>',
    re.I | re.S,
)
SVG_RE = re.compile(r"<svg\b[^>]*>.*?</svg>", re.I | re.S)
SIMPLIFIED_MARKERS = (
    "论文",
    "检查",
    "关于本站",
    "首页",
    "资料库",
    "范例试用",
)


def _about_html(client) -> str:
    response = client.get("/about")
    assert response.status_code == 200
    return response.text


def _compact(html: str) -> str:
    return html.replace(" ", "").replace("\n", "")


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


def test_about_header_has_brand_icon_and_single_home_link(client):
    html = _about_html(client)
    header = HEADER_RE.search(html)
    assert header is not None
    block = header.group(0)
    assert "回首頁" in block
    assert block.count("回首頁") == 1
    assert 'href="/"' in block
    svg = SVG_RE.search(block)
    assert svg is not None
    tag = svg.group(0)
    assert 'width="20"' in tag
    assert 'height="20"' in tag
    assert 'stroke-width="2"' in tag
    assert 'aria-hidden="true"' in tag
    assert "隱私權說明" not in block
    assert "服務條款" not in block
    assert "論文資料庫" not in block
    assert 'aria-label="頁尾導覽"' not in block
    home_links = re.findall(r'<a\b[^>]*href=["\']/(?:["\']|#)', block)
    assert len(home_links) == 2


def test_about_secondary_links_move_to_footer(client):
    html = _about_html(client)
    footer = FOOTER_RE.search(html)
    assert footer is not None
    block = footer.group(0)
    for label, href in (
        ("關於本站", "/about"),
        ("隱私權說明", "/privacy"),
        ("服務條款", "/terms"),
        ("論文資料庫", "/schools/"),
    ):
        assert label in block
        assert f'href="{href}"' in block
    compact = _compact(html)
    assert "min-height:44px" in compact


def test_about_skip_link_stays_hidden_until_focused(client):
    html = _about_html(client)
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


def test_about_hero_uses_concise_subtitle_and_feature_cards(client):
    html = _about_html(client)
    main = MAIN_RE.search(html)
    assert main is not None
    block = main.group(0)
    assert "<h1>關於本站</h1>" in block or "<h1>關於本站</h1>" in html
    assert "快速檢查論文格式，找出需要修改的地方。" in block
    assert "可以做什麼" not in block
    assert "<ul>" not in block
    cards = CARD_RE.findall(block)
    assert len(cards) == 3
    titles = ("格式檢查", "範例試用", "論文資料庫")
    for card, title in zip(cards, titles):
        assert title in card
        svg = SVG_RE.search(card)
        assert svg is not None
        tag = svg.group(0)
        assert 'width="24"' in tag
        assert 'height="24"' in tag
        assert 'stroke-width="2"' in tag
        assert 'aria-hidden="true"' in tag
        text = re.sub(r"<[^>]+>", "", card)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        assert title in "".join(lines)
        assert any(len(line) >= 8 and line != title for line in lines)


def test_about_limits_and_source_are_single_sentences(client):
    html = _about_html(client)
    main = MAIN_RE.search(html).group(0)
    assert "使用限制" in main
    assert "資料來源" in main
    assert "不能取代什麼" not in main
    disclaimer = "實際繳交仍以學校與系所規定為準"
    assert html.count(disclaimer) <= 1
    limits_at = main.find("使用限制")
    source_at = main.find("資料來源")
    assert limits_at != -1 and source_at != -1 and limits_at < source_at
    limits = re.sub(r"<[^>]+>", "", main[limits_at:source_at])
    source = re.sub(r"<[^>]+>", "", main[source_at:])
    limits_sentences = [part.strip() for part in re.split(r"[。！？]", limits) if part.strip() and part.strip() != "使用限制"]
    source_sentences = [part.strip() for part in re.split(r"[。！？]", source) if part.strip() and part.strip() != "資料來源"]
    assert len(limits_sentences) == 1
    assert len(source_sentences) == 1
    assert "國家圖書館" in source


def test_about_css_hierarchy_contrast_and_layout(client):
    html = _about_html(client)
    compact = _compact(html).lower()
    assert "background:#fff" in compact or "background:#ffffff" in compact
    assert "#334155" in compact
    assert "#0f766e" in compact
    assert _contrast_ratio("#334155", "#FFFFFF") >= 4.5
    assert _contrast_ratio("#0F766E", "#FFFFFF") >= 4.5
    assert "font-size:16px" in compact
    assert "font-size:28px" in compact
    assert "font-size:32px" in compact
    assert "max-width:960px" in compact
    assert "padding:16px" in compact or "padding:016px" in compact or "0 16px" in html
    assert "repeat(3,minmax(0,1fr))" in compact or "repeat(3,1fr)" in compact
    assert "grid-template-columns:minmax(0,1fr)" in compact or "grid-template-columns:1fr" in compact
    assert ":focus-visible" in html
    assert "overflow-x:hidden" in compact or "overflow-x: clip" in html.lower()
    assert 'lang="zh-TW"' in html or "lang='zh-TW'" in html
    visible = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    for marker in SIMPLIFIED_MARKERS:
        assert marker not in visible


def test_about_mobile_header_and_overflow_at_390px(client, app):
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
                page.goto(f"http://127.0.0.1:{port}/about", wait_until="networkidle")
                header = page.locator("header").first
                box = header.bounding_box()
                assert box is not None
                assert box["height"] <= 64
                overflow = page.evaluate(
                    "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
                )
                assert overflow is False
                home = page.get_by_role("link", name="回首頁")
                home_box = home.bounding_box()
                assert home_box is not None
                assert home_box["height"] >= 44
                cards = page.locator(".feature-card")
                assert cards.count() == 3
                first = cards.nth(0).bounding_box()
                second = cards.nth(1).bounding_box()
                assert first is not None and second is not None
                assert second["y"] >= first["y"] + first["height"] - 1
                page.keyboard.press("Tab")
                focused = page.evaluate("() => document.activeElement && document.activeElement.className")
                assert focused
            finally:
                browser.close()

            browser = playwright.chromium.launch()
            desktop = browser.new_page(viewport={"width": 1280, "height": 800})
            try:
                desktop.goto(f"http://127.0.0.1:{port}/about", wait_until="networkidle")
                cards = desktop.locator(".feature-card")
                boxes = [cards.nth(i).bounding_box() for i in range(3)]
                assert all(box is not None for box in boxes)
                ys = [box["y"] for box in boxes]
                assert max(ys) - min(ys) < 8
                h1_size = desktop.locator("h1").evaluate("el => getComputedStyle(el).fontSize")
                assert h1_size == "32px"
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)


def test_privacy_and_terms_keep_existing_legal_chrome(client):
    for path in ("/privacy", "/terms"):
        html = client.get(path).text
        assert "跳至主要內容" in html
        assert "回首頁" in html
        assert "關於本站" in html
