from __future__ import annotations

import re
import socket
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORAL_PANEL = ROOT / "web" / "src" / "OralPanel.jsx"
APP_JSX = ROOT / "web" / "src" / "App.jsx"
STYLES_CSS = ROOT / "web" / "src" / "styles.css"

SIMPLIFIED_MARKERS = (
    "口试",
    "题目",
    "上传",
    "论文",
    "选择",
    "文件",
)
ENGLISH_FILE_CHROME = ("Choose File", "No file chosen", "Browse")
REDUNDANT_PANEL_LEAD = "可貼上論文摘要或章節文字，或上傳 .docx／.txt。"


def _oral_src() -> str:
    return ORAL_PANEL.read_text(encoding="utf-8")


def _app_src() -> str:
    return APP_JSX.read_text(encoding="utf-8")


def _css() -> str:
    return STYLES_CSS.read_text(encoding="utf-8")


def _oral_page_block(src: str) -> str:
    marker = '{!job && page === "oral"'
    start = src.find(marker)
    assert start != -1
    end = src.find('{!job && page === "home"', start)
    assert end != -1
    return src[start:end]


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


def _rgb_to_hex(value: str) -> str:
    match = re.fullmatch(r"rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*[\d.]+)?\)", value.strip())
    assert match is not None, value
    return "#{:02x}{:02x}{:02x}".format(int(match.group(1)), int(match.group(2)), int(match.group(3)))


def test_oral_file_control_uses_traditional_chinese_button_and_keeps_native_input():
    src = _oral_src()
    assert 'type="file"' in src
    assert 'id="oral-file"' in src
    assert 'htmlFor="oral-file"' in src
    assert "選擇檔案" in src
    assert "尚未選擇檔案" in src
    assert "oral-file-btn" in src
    assert 'api("/api/oral/generate"' in src
    assert "產生口試題目" in src
    for marker in SIMPLIFIED_MARKERS:
        assert marker not in src
    for phrase in ENGLISH_FILE_CHROME:
        assert phrase not in src


def test_oral_panel_lead_drops_repeated_paste_or_upload_sentence():
    src = _oral_src()
    page = _oral_page_block(_app_src())
    assert REDUNDANT_PANEL_LEAD not in src
    assert "免費顯示 3 題完整內容，其餘題目需解鎖。" in src
    assert "這不會改動你的論文檔案。" in page
    assert "可貼上摘要或上傳文字檔" in page


def test_oral_file_button_css_is_touch_friendly_and_hides_native_chrome():
    css = _css()
    compact = css.replace(" ", "").replace("\n", "")
    assert ".oral-file-btn" in css
    assert ".oral-file-input" in css
    assert "min-height:44px" in compact or "min-height:48px" in compact
    file_rule = re.search(r"\.oral-file-input[^{]*\{[^}]+\}", css)
    assert file_rule is not None
    rule = file_rule.group(0).replace(" ", "").replace("\n", "")
    assert "display:none" not in rule
    assert "clip:" in rule or "opacity:0" in rule or "width:1px" in rule


def test_oral_file_picker_mobile_390px(client, app, tmp_path):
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

    sample = tmp_path / "口試摘要.txt"
    sample.write_text("研究動機與方法說明。", encoding="utf-8")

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

                visible_text = page.locator(".oral-page").inner_text()
                for phrase in ENGLISH_FILE_CHROME:
                    assert phrase not in visible_text
                for marker in SIMPLIFIED_MARKERS:
                    assert marker not in visible_text
                assert REDUNDANT_PANEL_LEAD not in visible_text
                assert "免費顯示 3 題完整內容，其餘題目需解鎖。" in visible_text

                choose = page.get_by_text("選擇檔案", exact=True)
                assert choose.is_visible()
                choose_box = choose.bounding_box()
                assert choose_box is not None
                assert choose_box["height"] >= 44
                assert choose_box["width"] >= 44

                status = page.locator(".oral-file-status")
                assert status.is_visible()
                assert status.inner_text().strip() == "尚未選擇檔案"

                file_input = page.locator("#oral-file")
                assert file_input.count() == 1
                assert file_input.get_attribute("type") == "file"
                assert file_input.get_attribute("aria-hidden") != "true"
                labelled = page.locator('label[for="oral-file"]')
                assert labelled.count() >= 1
                assert file_input.evaluate("el => el.disabled") is False

                colors = page.evaluate(
                    """() => {
                      const btn = document.querySelector(".oral-file-btn");
                      const status = document.querySelector(".oral-file-status");
                      const btnStyle = getComputedStyle(btn);
                      const statusStyle = getComputedStyle(status);
                      return {
                        btnColor: btnStyle.color,
                        btnBg: btnStyle.backgroundColor,
                        statusColor: statusStyle.color,
                        statusBg: getComputedStyle(status.parentElement).backgroundColor,
                      };
                    }"""
                )
                assert _contrast_ratio(_rgb_to_hex(colors["btnColor"]), _rgb_to_hex(colors["btnBg"])) >= 4.5
                status_bg = colors["statusBg"]
                if status_bg in ("rgba(0, 0, 0, 0)", "transparent"):
                    status_bg = "rgb(255, 255, 255)"
                assert _contrast_ratio(_rgb_to_hex(colors["statusColor"]), _rgb_to_hex(status_bg)) >= 4.5

                file_input.set_input_files(str(sample))
                page.wait_for_function(
                    "() => document.querySelector('.oral-file-status')?.textContent.includes('口試摘要.txt')"
                )
                assert "口試摘要.txt" in status.inner_text()
                assert "尚未選擇檔案" not in status.inner_text()
                remove = page.get_by_role("button", name="移除檔案")
                assert remove.is_visible()
                remove_box = remove.bounding_box()
                assert remove_box is not None
                assert remove_box["height"] >= 44
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
