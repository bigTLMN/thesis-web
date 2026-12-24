from __future__ import annotations

from pathlib import Path


SRC = Path(__file__).resolve().parents[1] / "web" / "src" / "App.jsx"


def _source() -> str:
    return SRC.read_text(encoding="utf-8")


def _function_body(src: str, name: str) -> str:
    marker = f"async function {name}("
    start = src.index(marker)
    brace = src.index("{", start)
    depth = 0
    for index, char in enumerate(src[brace:], brace):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return src[start : index + 1]
    raise AssertionError(f"unclosed function {name}")


def test_profile_reinspect_ignores_stale_job_resolution():
    src = _source()
    body = _function_body(src, "reinspectJobWithProfile")
    await_at = body.index("await api(")
    before_await = body[:await_at]
    after_await = body[await_at:]
    assert "const targetJobId" in before_await or "const requestJobId" in before_await
    assert "jobIdRef.current" in after_await
    set_profile_at = after_await.index("setProfileId(")
    commit_at = after_await.index("commitJob(")
    guard_at = after_await.index("jobIdRef.current")
    assert guard_at < set_profile_at
    assert guard_at < commit_at
    change_body = _function_body(src, "onProfileChange")
    assert "reinspectJobWithProfile(" in change_body


def test_save_profile_reinspects_open_job_and_blocks_when_busy():
    src = _source()
    body = _function_body(src, "saveProfile")
    assert "if (busy" in body
    assert "reinspectJobWithProfile(" in body or "/inspect" in body
    assert "jobIdRef.current" in body
    reinspect_at = body.index("reinspectJobWithProfile(") if "reinspectJobWithProfile(" in body else body.index("/inspect")
    set_created_at = body.find("setProfileId(created.id)")
    if set_created_at != -1:
        assert reinspect_at < set_created_at
    else:
        set_profile_at = body.rfind("setProfileId(")
        if set_profile_at != -1:
            assert reinspect_at < set_profile_at or "if (targetJobId)" in body
    assert 'onClick={saveProfile}' in src
    save_button = src[src.index("onClick={saveProfile}") - 180 : src.index("onClick={saveProfile}") + 80]
    assert "disabled=" in save_button
    assert "busy" in save_button
