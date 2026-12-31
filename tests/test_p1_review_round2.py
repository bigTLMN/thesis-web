from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "web" / "index.html"
APP_JSX = ROOT / "web" / "src" / "App.jsx"
SCHOOL_JS = ROOT / "web" / "src" / "schoolPreset.js"
NDLTD_JSX = ROOT / "web" / "src" / "NdltdSearchPanel.jsx"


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


def _static_fallback(html: str) -> str:
    start = html.index('id="static-fallback"')
    script_at = html.find("<script type=\"module\"", start)
    if script_at == -1:
        script_at = html.find("<script type='module'", start)
    return html[start : script_at if script_at != -1 else len(html)]


def test_boot_profile_failure_does_not_skip_billing_or_school_query():
    src = APP_JSX.read_text(encoding="utf-8")
    effect = _boot_effect(src)
    apply_body = _function_body(src, "applySchoolQuery")
    school_src = SCHOOL_JS.read_text(encoding="utf-8")

    naked = re.search(
        r"(?:const|let)\s+profileList\s*=\s*await\s+refreshProfiles\(\)\s*;\s*"
        r"await\s+Promise\.all",
        effect,
        re.S,
    )
    assert naked is None, "refreshProfiles 失敗不可讓外層 catch 跳過後續初始化"

    profiles_isolated = (
        re.search(r"refreshProfiles\(\)\s*\.then\(", effect)
        or re.search(r"refreshProfiles\(\)\s*\.catch\(", effect)
        or re.search(r"try\s*\{[\s\S]*refreshProfiles\(\)[\s\S]*\}\s*catch", effect)
        or "Promise.allSettled" in effect
    )
    assert profiles_isolated, "refreshProfiles 需獨立捕捉失敗"

    billing_independent = (
        "Promise.allSettled" in effect
        or "refreshBilling().catch" in effect
        or "refreshBilling().then" in effect
        or re.search(r"try\s*\{[\s\S]*refreshBilling\(\)[\s\S]*\}\s*catch", effect)
        or (
            "refreshBilling()" in effect
            and "restoreBillingOrders()" in effect
            and effect.find("refreshBilling") != effect.find("restoreBillingOrders")
            and (
                ".catch" in effect[effect.find("refreshBilling") - 40 : effect.find("refreshBilling") + 80]
                or "allSettled" in effect
            )
        )
    )
    assert billing_independent or (
        "refreshBilling()" in effect and "restoreBillingOrders()" in effect
    )
    assert "refreshBilling()" in effect
    assert "restoreBillingOrders()" in effect
    # Each billing call must not be solely gated behind a throwing profiles await.
    billing_at = effect.find("refreshBilling()")
    orders_at = effect.find("restoreBillingOrders()")
    apply_at = effect.find("applySchoolQuery")
    profiles_at = effect.find("refreshProfiles")
    assert profiles_at != -1 and billing_at != -1 and orders_at != -1 and apply_at != -1

    # If profiles are awaited, billing must still be reachable when that await fails.
    await_profiles = re.search(r"await\s+refreshProfiles\(\)", effect)
    if await_profiles:
        before_billing = effect[:billing_at]
        assert "catch" in before_billing or "finally" in before_billing or "allSettled" in effect, (
            "await refreshProfiles 失敗後仍須執行 refreshBilling"
        )

    assert "BUILTIN_PROFILE_IDS" in school_src
    assert "profileList" in apply_body or "profiles" in apply_body
    assert "resolveSchoolPreset" in apply_body
    # Empty / missing list must still be accepted.
    resolve_call = re.search(r"resolveSchoolPreset\(([^)]*)\)", apply_body)
    assert resolve_call is not None
    args = resolve_call.group(1)
    assert "profileList" in args or "profiles" in args
    assert "|| []" in apply_body or "profileList ||" in apply_body or "profiles ||" in args


def test_boot_and_busy_block_dropzone_keyboard_and_file_input():
    src = APP_JSX.read_text(encoding="utf-8")
    dropzone_key = _function_body(src, "onDropzoneKey")
    upload_body = _function_body(src, "uploadFile")

    assert "boot" in dropzone_key
    assert "busy" in dropzone_key
    click_at = dropzone_key.find("fileInputRef.current")
    assert click_at != -1
    guard_window = dropzone_key[:click_at]
    assert "boot" in guard_window
    assert "busy" in guard_window or "!busy" in guard_window

    file_input = re.search(
        r"<input[\s\S]*?ref=\{fileInputRef\}[\s\S]*?/>",
        src,
    )
    assert file_input is not None
    onchange = file_input.group(0)
    assert "boot" in onchange or (
        "onChange" in onchange and "boot" in src[src.find("ref={fileInputRef}") : src.find("ref={fileInputRef}") + 500]
    )
    # Hidden file input must ignore selection while booting.
    around = src[src.find("ref={fileInputRef}") - 80 : src.find("ref={fileInputRef}") + 420]
    assert "boot" in around
    assert "onUpload" in around or "uploadFile" in around

    home = src[src.index('{!job && page === "home"') :]
    assert "boot-inline" not in home
    assert "載入中…" not in home
    assert "boot" in upload_body or "if (boot" in src


def test_static_fallback_matches_react_homepage_structure():
    html = INDEX_HTML.read_text(encoding="utf-8")
    fallback = _static_fallback(html)
    app_src = APP_JSX.read_text(encoding="utf-8")
    ndltd_src = NDLTD_JSX.read_text(encoding="utf-8")

    slot_tags = re.findall(r"<span\b[^>]*\bdata-tmf-member-slot\b[^>]*>", html)
    assert len(slot_tags) == 1
    assert len(re.findall(r"<span\b[^>]*\bdata-tmf-member-slot\b[^>]*>", fallback)) == 1
    assert "data-tmf-member-slot" in app_src

    for label, href in (
        ("使用說明", "/guide"),
        ("價格與訂單", "/pricing"),
        ("口試練習", "/oral"),
        ("論文資料庫", "/schools/"),
        ("關於本站", "/about"),
    ):
        assert label in fallback
        assert href in fallback

    assert "公開使用 · 上傳後即可健檢" in fallback
    assert 'class="dropzone' in fallback or "className=\"dropzone" in fallback
    assert "選擇 Word 檔案" in fallback
    assert ".docx · 最大 25 MB" in fallback
    assert "用範例論文試玩（免上傳）" in fallback
    assert "選擇學校或系所規則" in fallback
    assert "台灣碩論常見預設（內建）" in fallback
    assert "複製／微調" in fallback
    profile_at = fallback.find("選擇學校或系所規則")
    dropzone_at = fallback.find('class="dropzone')
    if dropzone_at == -1:
        dropzone_at = fallback.find("className=\"dropzone")
    assert -1 not in (profile_at, dropzone_at)
    assert profile_at < dropzone_at, "規則選單須位於拖放區之前"
    app_src_order = APP_JSX.read_text(encoding="utf-8")
    home_start = app_src_order.find('page === "home"')
    home_block = app_src_order[home_start:]
    react_profile_at = home_block.find("renderProfilePicker(false)")
    react_dropzone_at = home_block.find('className={`dropzone')
    assert -1 not in (react_profile_at, react_dropzone_at)
    assert react_profile_at < react_dropzone_at, "React 首頁規則選單須位於拖放區之前"

    assert "先看問題" in fallback
    assert "知道怎麼改" in fallback
    assert "原檔不會被覆寫" in fallback
    assert 'class="steps"' in fallback or "class='steps'" in fallback

    assert "指導教授歷屆論文／研究主題查詢" in fallback
    assert "指導教授歷屆論文／研究主題查詢" in ndltd_src
    assert "ndltd-panel" in fallback
    assert "請輸入完整姓名" in fallback
    assert "查詢" in fallback

    upload_at = fallback.find('id="upload"')
    steps_at = fallback.find("先看問題")
    ndltd_at = fallback.find("指導教授歷屆論文／研究主題查詢")
    plans_at = fallback.find('id="landing-plans"')
    assert -1 not in (upload_at, steps_at, ndltd_at, plans_at)
    assert upload_at < steps_at < ndltd_at < plans_at

    style = html[html.find("<style>") : html.find("</style>")]
    for selector in (
        ".app-header",
        ".site-nav",
        ".dropzone",
        ".steps",
        ".ndltd-panel",
        ".landing-plan-grid",
        ".nav-toggle",
    ):
        assert selector in style, selector
    assert "max-width: 960px" in style or "max-width:960px" in style
    assert "max-width: 640px" in style or "max-width:640px" in style
    assert "載入中…" not in html


def test_spa_routes_react_pages_remain_in_app():
    src = APP_JSX.read_text(encoding="utf-8")
    assert '{!job && page === "guide"' in src
    assert '{!job && page === "pricing"' in src
    assert '{!job && page === "oral"' in src
    assert '{!job && page === "home"' in src


def test_entering_job_clears_upload_hash_so_refresh_restores_job():
    src = APP_JSX.read_text(encoding="utf-8")
    effect = _boot_effect(src)
    commit_body = _function_body(src, "commitJob")

    assert 'hash.replace(/^#/, "") === "upload"' in effect or 'hash === "upload"' in effect
    assert "skipRestoreForUpload" in effect

    helper = ""
    if "function clearUploadHash(" in src:
        helper = _function_body(src, "clearUploadHash")
    clearing = f"{commit_body}\n{helper}"
    assert "replaceState" in clearing, "進入工作後須清掉 #upload，重新整理才能恢復文件"
    assert "upload" in clearing
    assert "next?.id" in commit_body or "next &&" in commit_body or "if (next" in commit_body


def _hash_scroll_effect(src: str) -> str:
    marker = "document.getElementById(hash)?.scrollIntoView"
    start = src.find(marker)
    assert start != -1, "找不到依網址 hash 捲動的效果"
    effect_start = src.rfind("useEffect(() => {", 0, start)
    assert effect_start != -1
    effect_end = src.find("}, [", start)
    assert effect_end != -1
    close = src.find("]);", effect_end)
    assert close != -1
    return src[effect_start : close + 3]


def test_hash_scroll_runs_on_initial_navigation_not_job_poll():
    src = APP_JSX.read_text(encoding="utf-8")
    effect = _hash_scroll_effect(src)
    assert "scrollIntoView" in effect
    assert "if (boot)" in effect
    deps = effect[effect.rfind("}, [") + 4 : effect.rfind("]")]
    dep_names = {item.strip() for item in deps.split(",") if item.strip()}
    assert "boot" in dep_names
    assert "job" not in dep_names, "工作輪詢更新 job 時不可再次捲回 #main-content"
