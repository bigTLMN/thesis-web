from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_JSX = ROOT / "web" / "src" / "App.jsx"
INDEX_HTML = ROOT / "web" / "index.html"

EDITOR_FIELDS = (
    ("名稱", "profile-edit-name"),
    ("上邊界 mm", "profile-edit-margin-top"),
    ("下邊界 mm", "profile-edit-margin-bottom"),
    ("左邊界 mm", "profile-edit-margin-left"),
    ("右邊界 mm", "profile-edit-margin-right"),
    ("中文字型", "profile-edit-font-eastasia"),
    ("英文字型", "profile-edit-font-ascii"),
    ("內文字級 pt", "profile-edit-size"),
    ("行距倍數", "profile-edit-line-spacing"),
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


def test_profile_draft_is_bound_to_originating_document_and_profile():
    src = _source()
    start_body = _function_body(src, "startEditProfile")
    assert "job" in start_body
    assert "currentProfile.id" in start_body or "profileId" in start_body
    assert "profileDraft" in start_body or "editDraft" in start_body or "draftJob" in start_body

    open_body = _function_body(src, "openJob")
    commit_at = open_body.index("commitJob(")
    after_commit = open_body[commit_at:]
    assert "setEditRules(null)" in after_commit or "closeProfileDraft(" in after_commit
    assert "jobIdRef" in after_commit or "previousJobId" in open_body or "id !==" in open_body

    save_body = _function_body(src, "saveProfile")
    put_at = save_body.index("/api/profiles/")
    before_put = save_body[:put_at]
    assert "draftProfileId" in before_put or "profileDraft" in before_put or "editDraft" in before_put
    assert "draftJobId" in before_put or "profileDraft" in before_put or "editDraft" in before_put
    assert "return" in before_put
    assert "currentProfile.id" not in save_body[put_at : put_at + 80]


def test_rule_editor_inputs_have_accessible_names():
    src = _source()
    editor = _function_body(src, "renderProfileEditor")
    for label, field_id in EDITOR_FIELDS:
        assert f'htmlFor="{field_id}"' in editor or f"htmlFor='{field_id}'" in editor
        assert f">{label}</label>" in editor
        assert f'id="{field_id}"' in editor or f"id='{field_id}'" in editor
        label_at = editor.index(label)
        nearby = editor[max(0, label_at - 80) : label_at + 220]
        assert field_id in nearby


def test_open_job_clears_active_paragraph_when_switching_documents():
    src = _source()
    open_body = _function_body(src, "openJob")
    commit_at = open_body.index("commitJob(")
    after_commit = open_body[commit_at:]
    assert "setActivePara(null)" in after_commit
    assert "setActiveFindingId(null)" in after_commit


def test_school_preset_labels_do_not_repeat_reference_marker():
    src = _source()
    label_fn = _function_body(src, "profileOptionLabel")
    assert "參考預設" in label_fn
    assert "includes(" in label_fn or "indexOf(" in label_fn or "endsWith(" in label_fn

    html = INDEX_HTML.read_text(encoding="utf-8")
    assert "台大 NTU 參考預設（參考預設）" not in html
    assert "台大 NTU 參考預設" in html
    duplicated = re.findall(r"參考預設（參考預設）", html)
    assert duplicated == []
