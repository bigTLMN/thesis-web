from __future__ import annotations

import re

HEADER_RE = re.compile(r"<header\b[^>]*>.*?</header>", re.I | re.S)
MAIN_RE = re.compile(r"<main\b[^>]*>.*?</main>", re.I | re.S)
CHIP_RE = re.compile(
    r'<(?:li|span|div)\b[^>]*class="[^"]*\bprivacy-chip\b[^"]*"[^>]*>.*?</(?:li|span|div)>',
    re.I | re.S,
)
SVG_RE = re.compile(r"<svg\b[^>]*>.*?</svg>", re.I | re.S)
H2_RE = re.compile(r"<h2\b[^>]*>(.*?)</h2>", re.I | re.S)
SIMPLIFIED_MARKERS = (
    "隐私",
    "说明",
    "资料保存",
    "检查",
    "首页",
    "条款",
)

CHIP_LABELS = ("上傳檔案目前保存 7 天", "全程自動檢查", "原檔不覆寫")
REQUIRED_FACTS = (
    "上傳檔案與相關檢查資料會在一段時間後自動清除，目前設定為 7 天。原檔不會被系統直接覆寫。",
    "全程由系統自動檢查，不會人工查閱上傳檔案",
)
REQUIRED_LEGAL_MARKERS = (
    "Word",
    "檢查結果",
    "修復",
    "匿名工作階段",
    "cookie",
    "潤稿",
    "口試",
    "7 天",
    "原檔不會被系統直接覆寫",
    "不會人工查閱上傳檔案",
    "工作階段",
    "個資",
    "廣告",
    "聯絡",
)
REQUIRED_SECTION_HINTS = (
    ("資料", "處理"),
    ("保存",),
    ("公開",),
    ("Cookie", "cookie"),
    ("聯絡",),
)


def _privacy_html(client) -> str:
    response = client.get("/privacy")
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


def test_privacy_header_nav_is_compact_without_leftover_top_border(client):
    html = _privacy_html(client)
    header = HEADER_RE.search(html)
    assert header is not None
    block = header.group(0)
    assert "回首頁" in block
    assert "關於本站" in block
    assert "隱私權說明" in block
    compact = _compact(html).lower()
    assert "padding-top:28px" not in compact
    assert "margin:12px024px" not in compact
    header_css = compact[compact.find("header{") : compact.find("header{") + 180] if "header{" in compact else ""
    leftover_border = "border-top:" in header_css and "border-top:0" not in header_css and "border-top:none" not in header_css
    assert not leftover_border
    assert "border-top:" not in compact[compact.find("<header") : compact.find("</header>")]
    assert "min-height:44px" in compact
    nav_links = re.findall(r"<nav\b[^>]*>.*?</nav>", block, flags=re.I | re.S)
    assert nav_links
    assert "min-height:44px" in compact
    assert 'aria-label="主要導覽"' in block
    assert 'aria-label="頁尾導覽"' not in block


def test_privacy_summary_chips_sit_under_title_with_inline_svg(client):
    html = _privacy_html(client)
    main = MAIN_RE.search(html)
    assert main is not None
    block = main.group(0)
    h1_at = block.find("<h1")
    first_h2 = block.find("<h2")
    assert h1_at != -1 and first_h2 != -1 and h1_at < first_h2
    hero = block[h1_at:first_h2]
    chips = CHIP_RE.findall(hero)
    assert len(chips) == 3
    for chip, label in zip(chips, CHIP_LABELS):
        assert label in chip
        svg = SVG_RE.search(chip)
        assert svg is not None
        tag = svg.group(0)
        assert 'aria-hidden="true"' in tag
        assert "svg" in tag.lower()
    visible = _visible_text(html)
    assert "7 天" in visible
    assert "自動檢查" in visible
    assert "原檔" in visible and "覆寫" in visible
    compact = _compact(html).lower()
    assert "mainul:not(.privacy-chips)>li+li" in compact
    assert "mainli+li" not in compact


def test_privacy_keeps_legal_meaning_and_required_sections(client):
    html = _privacy_html(client)
    visible = _visible_text(html)
    for fact in REQUIRED_FACTS:
        assert fact in html
    for marker in REQUIRED_LEGAL_MARKERS:
        assert marker.lower() in visible.lower() or marker.lower() in html.lower()
    headings = [re.sub(r"<[^>]+>", "", heading).strip() for heading in H2_RE.findall(html)]
    assert len(headings) >= 5
    joined = " ".join(headings)
    for hints in REQUIRED_SECTION_HINTS:
        assert any(hint.lower() in joined.lower() for hint in hints)
    main = MAIN_RE.search(html).group(0)
    assert "<ul" in main or "<ol" in main
    compact = _compact(html).lower()
    has_divider = (
        "border-top:1px" in compact
        or "border-bottom:1px" in compact
        or "<hr" in html.lower()
    )
    assert has_divider
    intro_match = re.search(r"<h1\b[^>]*>.*?</h1>(.*?)<h2", html, flags=re.I | re.S)
    assert intro_match is not None
    intro_text = re.sub(r"<[^>]+>", "", intro_match.group(1))
    intro_text = re.sub(r"\s+", "", intro_text)
    for label in CHIP_LABELS:
        intro_text = intro_text.replace(label.replace(" ", ""), "")
    assert 8 <= len(intro_text) <= 80
    assert "不會誇大保護程度" in html or "實際做法" in html


def test_privacy_mobile_type_contrast_and_traditional_chinese(client):
    html = _privacy_html(client)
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
    assert "#3a3a3c" in compact or "#334155" in compact
    body_color = "#3A3A3C" if "#3a3a3c" in compact else "#334155"
    assert _contrast_ratio(body_color, "#FFFFFF") >= 4.5
    assert _contrast_ratio("#0A0A0A", "#FFFFFF") >= 4.5
    assert "overflow-x:hidden" in compact or "overflow-x:clip" in compact
    assert 'lang="zh-Hant"' in html or 'lang="zh-TW"' in html or 'lang="zh-Hant-TW"' in html
    visible = _visible_text(html)
    for marker in SIMPLIFIED_MARKERS:
        assert marker not in visible
    assert "隱私權說明" in visible


def test_privacy_mobile_layout_at_390px(client, app):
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
                page.goto(f"http://127.0.0.1:{port}/privacy", wait_until="networkidle")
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
                nav_links = page.locator("header nav a")
                assert nav_links.count() >= 4
                for index in range(nav_links.count()):
                    box = nav_links.nth(index).bounding_box()
                    assert box is not None
                    assert box["height"] >= 44
                    assert box["width"] >= 44 or nav_links.nth(index).inner_text().strip()
                chips = page.locator(".privacy-chip")
                assert chips.count() == 3
                header_border = page.locator("header").evaluate(
                    "el => getComputedStyle(el).borderTopWidth"
                )
                assert header_border in {"0px", ""}
                page.keyboard.press("Tab")
                focused = page.evaluate("() => document.activeElement && document.activeElement.className")
                assert focused
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)


def test_terms_page_keeps_existing_legal_copy(client):
    html = client.get("/terms").text
    assert "服務條款" in html
    assert "使用本站即表示你了解以下說明" in html
    assert "保存 7 天" not in html
    assert "privacy-chip" not in html
