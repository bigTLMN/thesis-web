from __future__ import annotations

import re
import socket
import threading
import time

from app.engine.profile import load_builtin
from app.format_pages import FORMAT_SCHOOLS
from app.school_preset import preset_spec_rows, school_preset_display_rows

MAIN_RE = re.compile(r"<main\b[^>]*>.*?</main>", re.I | re.S)
NOTE_RE = re.compile(r'<p class="fmt-note">(.*?)</p>', re.I | re.S)
CARD_RE = re.compile(
    r'<li\b[^>]*data-format-slug="([^"]+)"[^>]*>(.*?)</li>',
    re.I | re.S,
)
CHIP_RE = re.compile(
    r'<(?:span|li|div)\b[^>]*class="[^"]*\bfmt-chip\b[^"]*"[^>]*>.*?</(?:span|li|div)>',
    re.I | re.S,
)
SVG_RE = re.compile(r"<svg\b[^>]*>", re.I)
LONG_DISCLAIMER = (
    "本頁列出的是本站內建的「參考預設」檢查設定，並非學校或系所的正式規定；"
    "各系所可能另有要求，送交前請以你的系所最新公告的論文格式規範為準。"
)
SHORT_NAMES = {
    "ntu": "臺灣大學",
    "nthu": "清華大學",
    "nycu": "陽明交通大學",
    "ncku": "成功大學",
    "nccu": "政治大學",
    "nchu": "中興大學",
    "nsysu": "中山大學",
    "ncu": "中央大學",
    "ccu": "中正大學",
    "ntnu": "臺灣師範大學",
    "ntust": "臺灣科技大學",
    "ntut": "臺北科技大學",
}
SIMPLIFIED_MARKERS = ("论文", "检查", "预设", "首页", "学校", "边界")


def _formats_html(client) -> str:
    response = client.get("/formats/")
    assert response.status_code == 200
    return response.text


def _main(html: str) -> str:
    match = MAIN_RE.search(html)
    assert match is not None
    return match.group(0)


def _plain(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()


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


def _cards(html: str) -> list[tuple[str, str]]:
    cards = CARD_RE.findall(_main(html))
    assert len(cards) == 12
    return cards


def test_formats_index_disclaimer_is_one_short_sentence(client):
    html = _formats_html(client)
    main = _main(html)
    assert LONG_DISCLAIMER not in main
    assert "各系所可能另有要求" not in main
    note = NOTE_RE.search(main)
    assert note is not None
    text = _plain(note.group(1))
    sentences = [part.strip() for part in re.split(r"[。！？]", text) if part.strip()]
    assert len(sentences) == 1
    assert len(text) <= 32
    assert "參考預設" in text
    assert "正式規定" in text
    cards_at = main.find('class="fmt-grid"')
    note_at = main.find('class="fmt-note"')
    assert note_at != -1 and cards_at != -1 and note_at < cards_at


def test_formats_index_school_cards_are_whole_card_links_with_short_names(client):
    html = _formats_html(client)
    cards = _cards(html)
    slugs = [slug for slug, _inner in cards]
    assert slugs == [item[0] for item in FORMAT_SCHOOLS]
    for slug, inner in cards:
        href = f"/formats/{slug}/"
        assert f'href="{href}"' in inner
        link = re.search(rf'<a\b[^>]*href="{re.escape(href)}"[^>]*>(.*?)</a>', inner, flags=re.S)
        assert link is not None
        body = link.group(1)
        assert SHORT_NAMES[slug] in _plain(body)
        assert "論文格式檢查" not in _plain(body)
        assert "<h2" in body
        assert inner.strip().startswith("<a")
        assert CHIP_RE.search(body)


def test_formats_index_cards_use_compact_spec_chips_with_svg(client):
    html = _formats_html(client)
    for slug, inner in _cards(html):
        chips = CHIP_RE.findall(inner)
        specs = []
        for chip in chips:
            spec = re.search(r'data-spec="([^"]+)"', chip)
            assert spec is not None
            specs.append(spec.group(1))
            svg = SVG_RE.search(chip)
            assert svg is not None
            tag = svg.group(0)
            assert 'width="20"' in tag
            assert 'height="20"' in tag
            assert 'stroke-width="2"' in tag
            assert 'aria-hidden="true"' in tag
            assert "lucide" in tag
        assert specs[:3] == ["margins", "fonts", "line-spacing"]
        text = _plain(inner)
        assert "；" not in text
        assert "邊界 上" not in text
        assert slug


def test_formats_index_chip_values_match_existing_presets(client):
    html = _formats_html(client)
    by_slug = {slug: inner for slug, inner in _cards(html)}
    for slug, preset_id, _name, _sid in FORMAT_SCHOOLS:
        profile = load_builtin(preset_id)
        display = {key: value for key, _label, value in school_preset_display_rows(profile)}
        raw = {key: value for key, _label, value in preset_spec_rows(profile)}
        inner = by_slug[slug]
        chips = {re.search(r'data-spec="([^"]+)"', chip).group(1): _plain(chip) for chip in CHIP_RE.findall(inner)}
        margins = chips["margins"]
        if "四邊" in display["margins"]:
            assert "四邊" in margins
            number = re.search(r"(\d+(?:\.\d+)?)", display["margins"]).group(1)
            assert number in margins
        else:
            for token in re.findall(r"\d+(?:\.\d+)?", raw["margins"]):
                assert token in margins
        assert profile["fonts"]["eastAsia"] in chips["fonts"]
        spacing = re.search(r"\d+(?:\.\d+)?", raw["line-spacing"]).group(0)
        assert spacing in chips["line-spacing"]


def test_formats_index_css_is_mobile_first_with_touch_and_contrast(client):
    html = _formats_html(client)
    compact = _compact(html).lower()
    assert "grid-template-columns:minmax(0,1fr)" in compact or "grid-template-columns:1fr" in compact
    assert "min-height:44px" in compact
    assert ".fmt-card" in html
    assert "#1f2933" in compact or "var(--text)" in html
    assert _contrast_ratio("#1F2933", "#FFFFFF") >= 4.5
    assert _contrast_ratio("#1D4E89", "#E8F0FA") >= 4.5
    assert _contrast_ratio("#7C2D12", "#FFF7ED") >= 4.5
    assert _contrast_ratio("#5F6B7A", "#F7F8FB") >= 4.5
    visible = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    for marker in SIMPLIFIED_MARKERS:
        assert marker not in visible
    assert 'lang="zh-Hant-TW"' in html or 'lang="zh-TW"' in html


def test_format_detail_pages_keep_disclaimer_cta_and_urls(client):
    html = client.get("/formats/ntu/").text
    assert "參考預設" in html
    assert "正式規定" in html
    assert 'href="/?preset=ntu-thesis#upload"' in html
    assert 'href="/formats/"' in html
    index = _formats_html(client)
    for slug, _pid, _name, _sid in FORMAT_SCHOOLS:
        assert f'href="/formats/{slug}/"' in index


def test_formats_index_mobile_cards_are_stacked_and_tappable(client, app):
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
                page.goto(f"http://127.0.0.1:{port}/formats/", wait_until="networkidle")
                overflow = page.evaluate(
                    "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
                )
                assert overflow is False
                cards = page.locator(".fmt-grid a.fmt-card")
                assert cards.count() == 12
                first = cards.nth(0).bounding_box()
                second = cards.nth(1).bounding_box()
                assert first is not None and second is not None
                assert first["height"] >= 44
                assert first["width"] >= 300
                assert second["y"] >= first["y"] + first["height"] - 1
                note = page.locator(".fmt-note").bounding_box()
                heading = page.locator("h1").bounding_box()
                assert note is not None and heading is not None
                assert note["height"] <= 72
                cards.nth(0).click()
                page.wait_for_url("**/formats/ntu/")
                assert page.locator("h1").inner_text().startswith("國立臺灣大學")
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
