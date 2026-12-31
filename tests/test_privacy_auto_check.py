from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "web" / "index.html"
LANDING_DATA = ROOT / "web" / "src" / "landing" / "landingData.js"
SCHOOL_JS = ROOT / "web" / "src" / "schoolPreset.js"

AUTO_CHECK = "全程由系統自動檢查，不會人工查閱上傳檔案"
FILE_RETENTION_NOTE_RE = re.compile(
    r'export const FILE_RETENTION_NOTE\s*=\s*"((?:\\.|[^"\\])*)"',
)
RETENTION_P_RE = re.compile(
    r'<p class="file-retention-note">(.*?)</p>',
    re.S,
)
LINK_RE = re.compile(r"<a\b[^>]*>.*?</a>", re.I | re.S)


def _js_file_retention_note(path: Path) -> str:
    match = FILE_RETENTION_NOTE_RE.search(path.read_text(encoding="utf-8"))
    assert match is not None, f"{path} 缺少 FILE_RETENTION_NOTE"
    return match.group(1)


def _static_fallback_retention_text(html: str) -> str:
    match = RETENTION_P_RE.search(html)
    assert match is not None, "缺少 file-retention-note 段落"
    text = LINK_RE.sub("", match.group(1))
    return re.sub(r"\s+", " ", text).strip()


def test_homepage_html_states_automatic_check_without_manual_review(client):
    home = client.get("/")
    assert home.status_code == 200
    assert AUTO_CHECK in home.text


def test_file_retention_note_js_constants_include_automatic_check():
    landing = _js_file_retention_note(LANDING_DATA)
    school = _js_file_retention_note(SCHOOL_JS)
    assert AUTO_CHECK in landing
    assert AUTO_CHECK in school


def test_static_fallback_and_react_retention_text_are_identical():
    html = INDEX_HTML.read_text(encoding="utf-8")
    static_text = _static_fallback_retention_text(html)
    landing = _js_file_retention_note(LANDING_DATA)
    school = _js_file_retention_note(SCHOOL_JS)
    assert AUTO_CHECK in static_text
    assert static_text == landing
    assert landing == school
    details = re.search(r"<details\b[^>]*>.*?file-retention-note.*?</details>", html, re.S)
    assert details is not None, "完整檔案保存說明須放在可收合的 details 內"
    assert 'class="file-retention-note"' in details.group(0)
    app_src = (ROOT / "web" / "src" / "App.jsx").read_text(encoding="utf-8")
    assert "<details" in app_src
    assert 'className="file-retention-note"' in app_src


def test_privacy_page_states_automatic_check_without_manual_review(client):
    response = client.get("/privacy")
    assert response.status_code == 200
    assert AUTO_CHECK in response.text
    assert "上傳檔案與相關檢查資料會在一段時間後自動清除，目前設定為 7 天。原檔不會被系統直接覆寫。" in response.text
