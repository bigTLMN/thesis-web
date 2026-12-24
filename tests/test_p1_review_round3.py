from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "web" / "index.html"
APP_JSX = ROOT / "web" / "src" / "App.jsx"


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


def _head(html: str) -> str:
    start = html.lower().index("<head")
    end = html.lower().index("</head>")
    return html[start:end]


def _static_fallback(html: str) -> str:
    start = html.index('id="static-fallback"')
    script_at = html.find('<script type="module"', start)
    if script_at == -1:
        script_at = html.find("<script type='module'", start)
    return html[start : script_at if script_at != -1 else len(html)]


def _marks_user_profile_choice(body: str) -> bool:
    return "urlProfileAppliedRef.current = true" in body or "markUserProfileChoice(" in body


def test_static_fallback_profile_controls_are_noninteractive_display():
    html = INDEX_HTML.read_text(encoding="utf-8")
    fallback = _static_fallback(html)
    style = html[html.find("<style>") : html.find("</style>")]

    select = re.search(r'<select\b[^>]*\bid=["\']profile-select-hero["\'][^>]*>', fallback)
    assert select is not None
    assert re.search(r"\bdisabled\b", select.group(0)), "靜態首屏學校規則 select 須為 disabled 展示狀態"

    copy_btn = re.search(
        r'<button\b[^>]*>\s*複製／微調\s*</button>',
        fallback,
    )
    assert copy_btn is not None
    assert 'type="button"' in copy_btn.group(0) or "type='button'" in copy_btn.group(0)
    assert re.search(r"\bdisabled\b", copy_btn.group(0)), "靜態「複製／微調」須為 disabled button"

    assert "#profile-select-hero" in style or "profile-select-hero" in style
    disabled_select_keeps_color = re.search(
        r"#profile-select-hero:disabled[^{]*\{[^}]*color:\s*#0a0a0a",
        style,
    ) or re.search(
        r"profile-select-hero:disabled[^{]*\{[^}]*-webkit-text-fill-color:\s*#0a0a0a",
        style,
    )
    assert disabled_select_keeps_color, "disabled select 不可灰到看起來壞掉，須維持原色"
    disabled_copy_keeps_color = (
        re.search(r"\.profile-row\s+\.btn-secondary:disabled[^{]*\{[^}]*color:\s*#0a0a0a", style)
        or re.search(r"\.btn-secondary:disabled[^{]*\{[^}]*color:\s*#0a0a0a", style)
    )
    assert disabled_copy_keeps_color, "disabled「複製／微調」須維持原色外觀"


def test_start_edit_profile_marks_user_choice_and_boot_disables_copy():
    src = APP_JSX.read_text(encoding="utf-8")
    start_body = _function_body(src, "startEditProfile")
    change_body = _function_body(src, "onProfileChange")
    save_body = _function_body(src, "saveProfile")
    open_body = _function_body(src, "openJob")
    editor_body = _function_body(src, "renderProfileEditor")

    assert _marks_user_profile_choice(start_body), "開啟規則編輯器須標記使用者選擇"
    assert _marks_user_profile_choice(change_body)
    assert _marks_user_profile_choice(save_body)
    assert _marks_user_profile_choice(open_body)
    assert _marks_user_profile_choice(editor_body), "修改規則編輯器須標記使用者選擇"

    copy_buttons = re.findall(
        r"<button\b[^>]*onClick=\{startEditProfile\}[^>]*>\s*複製／微調\s*</button>",
        src,
    )
    assert len(copy_buttons) >= 2
    for button in copy_buttons:
        assert "disabled=" in button
        assert "boot" in button

    set_profile_calls = list(re.finditer(r"setProfileId\(", src))
    assert set_profile_calls
    user_markers = ("onProfileChange", "openJob", "saveProfile", "reinspectJobWithProfile")
    for call in set_profile_calls:
        window = src[max(0, call.start() - 240) : call.end() + 40]
        if "resolved.profileId" in window:
            continue  # ?school= 系統預選
        assert any(name in src[max(0, call.start() - 800) : call.start()] or name in window for name in user_markers) or _marks_user_profile_choice(window)


def test_subpage_hides_static_fallback_before_paint_and_homepage_keeps_it():
    html = INDEX_HTML.read_text(encoding="utf-8")
    head = _head(html)
    fallback = _static_fallback(html)

    scripts = re.findall(r"<script\b(?![^>]*\bsrc=)[^>]*>(.*?)</script>", head, re.I | re.S)
    inline = "\n".join(scripts)
    assert "location.pathname" in inline
    assert "spa-subpage" in inline
    assert '"/"' in inline or "'/'" in inline
    assert "classList" in inline or "className" in inline
    # Trailing slash such as /guide/ must still count as a subpage.
    assert "replace(" in inline or "/guide/" in inline or '!== "/"' in inline or "!== '/'" in inline

    style = html[html.find("<style>") : html.find("</style>")]
    hide_rule = re.search(
        r"html\.spa-subpage\s+#static-fallback\s*\{[^}]*display\s*:\s*none",
        style,
    )
    assert hide_rule is not None

    script_at = head.find("location.pathname")
    style_at = head.find("<style>")
    assert script_at != -1 and style_at != -1
    assert script_at < style_at, "子頁隱藏 fallback 的 script 須在首次繪製前執行"

    assert "論文格式健檢" in fallback
    assert 'id="upload"' in fallback
    assert "選擇學校或系所規則" in fallback
    assert "<h1" in fallback


def test_served_homepage_keeps_static_fallback_and_subpages_carry_hide_script(client):
    home = client.get("/")
    assert home.status_code == 200
    assert 'id="static-fallback"' in home.text
    assert "論文格式健檢" in home.text
    assert 'id="profile-select-hero"' in home.text
    assert "選擇學校或系所規則" in home.text
    assert "複製／微調" in home.text

    for path in ("/guide", "/guide/", "/pricing", "/pricing/", "/oral", "/oral/"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert "location.pathname" in resp.text, path
        assert "spa-subpage" in resp.text, path
        assert "html.spa-subpage #static-fallback" in resp.text, path
