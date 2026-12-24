from __future__ import annotations

from lxml import etree

from tests.conftest import make_bad_docx, set_run_font
from tests.test_ai import (
    W_NS,
    _append_to_first_paragraph,
    _save_custom_docx,
    _upload_patched,
)
from tests.test_api import upload, wait_job

EXISTING_PARAGRAPH_KEYS = {
    "paragraph_index",
    "text",
    "is_heading",
    "can_apply",
    "apply_block_reason",
}


def _upload_plain(client, tmp_path, name="plain.docx"):
    def builder(doc):
        p = doc.add_paragraph()
        run = p.add_run("這是一段可安全寫回的純文字段落。")
        set_run_font(run, "標楷體", "Times New Roman", 12)

    payload = _save_custom_docx(tmp_path / name, builder)
    created = upload(client, payload, name)
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready", "error"})
    return job_id


def _target_nonempty(client, job_id: str) -> dict:
    data = client.get(f"/api/jobs/{job_id}/paragraphs")
    assert data.status_code == 200, data.text
    paras = data.json()["paragraphs"]
    return next(p for p in paras if p["text"].strip())


def test_plain_paragraph_is_writable_and_keeps_existing_fields(client, tmp_path):
    job_id = _upload_plain(client, tmp_path)
    data = client.get(f"/api/jobs/{job_id}/paragraphs")
    assert data.status_code == 200, data.text
    paras = data.json()["paragraphs"]
    assert paras
    target = next(p for p in paras if "純文字段落" in p["text"])
    assert EXISTING_PARAGRAPH_KEYS.issubset(target)
    assert target["writable"] is True
    assert target["write_note"] is None
    assert target["can_apply"] is True
    assert target["apply_block_reason"] is None


def test_hyperlink_paragraph_is_not_writable(client, tmp_path):
    snippet = (
        f'<w:hyperlink xmlns:w="{W_NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rId9">'
        "<w:r><w:t>連結文字</w:t></w:r></w:hyperlink>"
    )
    job_id = _upload_patched(
        client,
        tmp_path,
        "hyperlink-round4.docx",
        lambda root: _append_to_first_paragraph(root, snippet),
    )
    target = _target_nonempty(client, job_id)
    assert EXISTING_PARAGRAPH_KEYS.issubset(target)
    assert target["writable"] is False
    assert isinstance(target["write_note"], str) and target["write_note"].strip()
    assert target["can_apply"] is False


def test_fldsimple_paragraph_is_not_writable(client, tmp_path):
    snippet = (
        f'<w:fldSimple xmlns:w="{W_NS}" w:instr=" PAGE ">'
        "<w:r><w:t>12</w:t></w:r>"
        "</w:fldSimple>"
    )
    job_id = _upload_patched(
        client,
        tmp_path,
        "fldsimple-round4.docx",
        lambda root: _append_to_first_paragraph(root, snippet),
    )
    target = _target_nonempty(client, job_id)
    assert EXISTING_PARAGRAPH_KEYS.issubset(target)
    assert target["writable"] is False
    assert isinstance(target["write_note"], str) and target["write_note"].strip()
    assert target["can_apply"] is False


def test_check_paragraph_writable_reuses_apply_safety_checks():
    from app.engine.apply_ai import apply_eligibility, check_paragraph_writable
    from app.engine.xmlutil import parse_xml

    plain = parse_xml(
        f'<w:p xmlns:w="{W_NS}"><w:r><w:t>純文字段落</w:t></w:r></w:p>'
    )
    hyper = parse_xml(
        f'<w:p xmlns:w="{W_NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<w:r><w:t>見</w:t></w:r>"
        '<w:hyperlink r:id="rId9"><w:r><w:t>連結</w:t></w:r></w:hyperlink>'
        "</w:p>"
    )
    field = parse_xml(
        f'<w:p xmlns:w="{W_NS}">'
        '<w:fldSimple w:instr=" PAGE "><w:r><w:t>3</w:t></w:r></w:fldSimple>'
        "</w:p>"
    )

    assert check_paragraph_writable(plain) == (True, None)
    assert apply_eligibility(plain)[0] is True

    ok_h, note_h = check_paragraph_writable(hyper)
    assert ok_h is False
    assert isinstance(note_h, str) and note_h.strip()
    assert apply_eligibility(hyper)[0] is False

    ok_f, note_f = check_paragraph_writable(field)
    assert ok_f is False
    assert isinstance(note_f, str) and note_f.strip()
    assert apply_eligibility(field)[0] is False


def test_legacy_docx_paragraphs_expose_writable(client, tmp_path):
    src = make_bad_docx(tmp_path / "legacy-round4.docx")
    created = upload(client, src.read_bytes(), "legacy-round4.docx")
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready"})
    paras = client.get(f"/api/jobs/{job_id}/paragraphs").json()["paragraphs"]
    nonempty = [p for p in paras if p["text"].strip()]
    assert nonempty
    for item in nonempty:
        assert "writable" in item
        assert "write_note" in item
        assert item["writable"] is item["can_apply"]
        if item["writable"]:
            assert item["write_note"] is None
        else:
            assert isinstance(item["write_note"], str) and item["write_note"].strip()
