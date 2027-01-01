from __future__ import annotations

import re
import socket
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_JSX = ROOT / "web" / "src" / "App.jsx"
ORAL_PANEL = ROOT / "web" / "src" / "OralPanel.jsx"
STYLES_CSS = ROOT / "web" / "src" / "styles.css"

ORAL_NOTE = "這不會改動你的論文檔案。"
SIMPLIFIED_MARKERS = (
    "口试",
    "题目",
    "上传",
    "论文",

)


def _app_src() -> str:
    return APP_JSX.read_text(encoding="utf-8")


def _oral_src() -> str:
    return ORAL_PANEL.read_text(encoding="utf-8")


def _css() -> str:
    return STYLES_CSS.read_text(encoding="utf-8")


def _oral_page_block(src: str) -> str:
    marker = '{!job && page === "oral"'
    start = src.find(marker)
    assert start != -1
    end = src.find('{!job && page === "home"', start)
    assert end != -1
    return src[start:end]


def test_oral_title_has_small_inline_svg_and_keeps_file_safety_note():
    src = _app_src()
    block = _oral_page_block(src)
    assert "oral-page" in block
    h1 = re.search(r"<h1\b[^>]*>.*?</h1>", block, flags=re.S)
    assert h1 is not None
    heading = h1.group(0)
    assert "口試練習" in heading
    assert "<IconOral" in heading or "<svg" in heading
    icon_fn = re.search(r"function IconOral\(\) \{.*?\n\}", src, flags=re.S)
    assert icon_fn is not None
    svg = re.search(r"<svg\b[^>]*>", icon_fn.group(0) + heading)
    assert svg is not None
    tag = svg.group(0)
    assert 'aria-hidden="true"' in tag
    width = re.search(r'(?<![\w-])width="(\d+)"', tag)
    height = re.search(r'(?<![\w-])height="(\d+)"', tag)
    assert width is not None and height is not None
    assert 16 <= int(width.group(1)) <= 24
    assert 16 <= int(height.group(1)) <= 24
    assert ORAL_NOTE in block
    assert "產生口試題目" not in heading


def test_oral_form_keeps_existing_inputs_and_primary_button_label():
    src = _oral_src()
    assert 'id="oral-text"' in src
    assert "論文摘要或章節文字" in src
    assert 'type="file"' in src
    assert "產生口試題目" in src
    assert "產生題目中…" in src
    assert 'htmlFor="oral-text"' in src
    assert 'id="oral-file"' in src
    assert 'htmlFor="oral-file"' in src
    assert "docx" in src and "txt" in src


def test_oral_css_makes_input_and_primary_button_clear_on_mobile():
    css = _css()
    oral_css = css[css.find(".oral-page") :]
    assert oral_css.startswith(".oral-page")
    compact = oral_css.replace(" ", "").replace("\n", "")
    assert ".oral-file-btn" in oral_css or ".oral-file-btn" in css
    assert "display:block" in compact or "display:flex" in compact
    assert ".btn-primary" in oral_css
    assert "min-height:48px" in compact
    assert "width:100%" in compact


def test_oral_copy_stays_traditional_chinese():
    visible = _oral_page_block(_app_src()) + _oral_src()
    for marker in SIMPLIFIED_MARKERS:
        assert marker not in visible
    assert "口試練習" in visible
    assert ORAL_NOTE in visible
    assert "產生口試題目" in visible


def test_oral_mobile_layout_at_390px(client, app):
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
                page.goto(f"http://127.0.0.1:{port}/oral", wait_until="networkidle")
                page.wait_for_selector("#oral-text")
                overflow = page.evaluate(
                    "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
                )
                assert overflow is False
                heading = page.locator("h1.hero-title")
                assert "口試練習" in heading.inner_text()
                icon = heading.locator("svg")
                assert icon.count() == 1
                icon_box = icon.bounding_box()
                assert icon_box is not None
                assert 16 <= icon_box["width"] <= 24
                assert 16 <= icon_box["height"] <= 24
                assert ORAL_NOTE in page.locator(".hero-lead").inner_text()
                textarea = page.locator("#oral-text")
                assert textarea.is_visible()
                text_box = textarea.bounding_box()
                assert text_box is not None
                assert text_box["width"] >= 300
                file_input = page.locator(".oral-form input[type=file]")
                assert file_input.count() == 1
                assert file_input.get_attribute("type") == "file"
                choose = page.get_by_text("選擇檔案", exact=True)
                assert choose.is_visible()
                file_box = choose.bounding_box()
                assert file_box is not None
                assert file_box["height"] >= 44
                button = page.get_by_role("button", name="產生口試題目")
                assert button.is_visible()
                button_box = button.bounding_box()
                assert button_box is not None
                assert button_box["height"] >= 48
                assert button_box["width"] >= text_box["width"] - 4
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
