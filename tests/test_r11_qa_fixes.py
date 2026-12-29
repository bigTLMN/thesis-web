from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_JSX = ROOT / "web" / "src" / "App.jsx"


def _source() -> str:
    return APP_JSX.read_text(encoding="utf-8")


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


def test_run_inspect_button_disabled_while_busy_and_guards_double_submit():
    src = _source()
    inspect_at = src.index("onClick={runInspect}")
    button = src[src.rfind("<button", 0, inspect_at) : src.index(">", inspect_at) + 1]
    assert "disabled=" in button
    assert "busy" in button
    body = _function_body(src, "runInspect")
    before_busy = body[: body.index("setBusy(")]
    assert "busy" in before_busy or "actionLockRef" in before_busy
    assert "return" in before_busy


def test_save_profile_keeps_editor_open_after_selection_change():
    src = _source()
    body = _function_body(src, "saveProfile")
    close_at = body.index("setEditRules(null)")
    before_close = body[:close_at]
    assert "jobIdRef" in before_close
    assert "return" in before_close


def test_save_and_inspect_finally_do_not_clear_busy_after_selection_change():
    src = _source()
    for name in ("saveProfile", "runInspect"):
        body = _function_body(src, name)
        finally_body = body[body.index("finally") :]
        clear_at = finally_body.index('setBusy("")')
        before_clear = finally_body[:clear_at]
        assert "jobIdRef" in before_clear
    open_body = _function_body(src, "openJob")
    commit_at = open_body.index("commitJob(")
    after_commit = open_body[commit_at:]
    assert 'setBusy("")' in after_commit or "setBusy(" in after_commit


def test_rewrite_busy_is_scoped_to_target_job():
    src = _source()
    body = _function_body(src, "runRewrite")
    assert "aiBusyJobId" in src
    assert "aiBusyJobId" in body or "requestJobId" in body
    finally_body = body[body.index("finally") :]
    assert "aiBusyJobId" in finally_body or "requestJobId" in finally_body
    assert "setAiBusy(false)" not in finally_body
    ui = src[src.index("開始潤稿") - 220 : src.index("開始潤稿") + 40]
    assert "aiBusyJobId" in src
    assert "job?.id" in src or "job.id" in src
    assert "aiBusy" in ui
