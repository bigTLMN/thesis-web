from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_JSX = ROOT / "web" / "src" / "App.jsx"

BUSY_CLEAR_FUNCS = (
    "reinspectJobWithProfile",
    "runUnlockFix",
    "runFix",
    "applyCollected",
)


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


def test_delayed_action_finally_does_not_clear_busy_after_selection_change():
    src = _source()
    for name in BUSY_CLEAR_FUNCS:
        body = _function_body(src, name)
        before_request = body[: body.index("await ")]
        assert "job.id" in before_request or "targetJob.id" in before_request
        assert "targetJobId" in before_request or "requestJobId" in before_request
        finally_body = body[body.index("finally") :]
        clear_at = finally_body.index('setBusy("")')
        before_clear = finally_body[:clear_at]
        assert "jobIdRef" in before_clear
        assert "targetJobId" in before_clear or "requestJobId" in before_clear


def test_r11_save_and_inspect_busy_guards_remain():
    src = _source()
    for name in ("saveProfile", "runInspect"):
        body = _function_body(src, name)
        finally_body = body[body.index("finally") :]
        clear_at = finally_body.index('setBusy("")')
        before_clear = finally_body[:clear_at]
        assert "jobIdRef" in before_clear
    inspect_finally = _function_body(src, "runInspect")
    inspect_finally = inspect_finally[inspect_finally.index("finally") :]
    assert "inspectLockRef" in inspect_finally
    lock_clear_at = inspect_finally.index("inspectLockRef.current = null")
    busy_clear_at = inspect_finally.index('setBusy("")')
    assert lock_clear_at < busy_clear_at
