from __future__ import annotations

import io
import logging
import threading
import time
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from lxml import etree

from tests.conftest import grant_single_fix, make_bad_docx, set_run_font
from tests.test_api import upload, wait_job

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
SECRET_PARA = "UNIQUE_THESIS_PARAGRAPH_TEXT_ZXQ_請勿出現在日誌"


def _mock_ai(monkeypatch, text="潤稿後的學術段落。"):
    def fake(prompt, model):
        return text

    monkeypatch.setattr("app.ai.run_ai", fake)


def _ready_job(client, tmp_path, name="ai.docx"):
    src = make_bad_docx(tmp_path / name)
    created = upload(client, src.read_bytes(), name)
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready"})
    return job_id, src.read_bytes()


def _first_body_index(client, job_id: str) -> int:
    data = client.get(f"/api/jobs/{job_id}/paragraphs")
    assert data.status_code == 200, data.text
    for item in data.json()["paragraphs"]:
        if item["text"].strip() and not item["is_heading"]:
            return item["paragraph_index"]
    raise AssertionError("no body paragraph")


def _save_custom_docx(path: Path, builder) -> bytes:
    doc = Document()
    builder(doc)
    doc.save(path)
    return path.read_bytes()


def _patch_document_xml(docx_bytes: bytes, mutator) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(docx_bytes), "r")
    parts = {name: src.read(name) for name in src.namelist()}
    src.close()
    root = etree.fromstring(parts["word/document.xml"])
    mutator(root)
    parts["word/document.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, content in parts.items():
            zf.writestr(name, content)
    return out.getvalue()


def test_ai_status_shape(client):
    r = client.get("/api/ai/status")
    assert r.status_code == 200, r.text
    data = r.json()
    assert set(data) == {"enabled"}
    assert data["enabled"] is True
    assert "model" not in data
    assert "daily_remaining_session" not in data
    assert "daily_remaining_global" not in data
    assert "max_chars" not in data
    blob = str(data)
    assert "/home/" not in blob
    assert "cursor-agent" not in blob
    assert "THESIS_AI" not in blob


def test_rewrite_and_apply_owner_only(client, other_client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch)
    job_id, _orig = _ready_job(client, tmp_path, "owner.docx")
    idx = _first_body_index(client, job_id)
    stolen = other_client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "academic"},
    )
    assert stolen.status_code == 403, stolen.text
    ok = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "academic"},
    )
    assert ok.status_code == 200, ok.text
    rewrite_id = ok.json()["rewrite_id"]
    stolen_apply = other_client.post(
        f"/api/jobs/{job_id}/apply-ai",
        json={"rewrite_ids": [rewrite_id]},
    )
    assert stolen_apply.status_code == 403, stolen_apply.text
    stolen_paras = other_client.get(f"/api/jobs/{job_id}/paragraphs")
    assert stolen_paras.status_code == 403, stolen_paras.text


def test_rewrite_rejects_over_2000_and_unknown_field(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch)

    def builder(doc):
        p = doc.add_paragraph()
        run = p.add_run("甲" * 2001)
        set_run_font(run, "標楷體", "Times New Roman", 12)

    payload = _save_custom_docx(tmp_path / "long.docx", builder)
    created = upload(client, payload, "long.docx")
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready", "error"})
    r = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": 0, "mode": "academic"},
    )
    assert r.status_code == 400, r.text

    job_id2, _ = _ready_job(client, tmp_path, "unknown.docx")
    idx = _first_body_index(client, job_id2)
    bad = client.post(
        f"/api/jobs/{job_id2}/rewrite",
        json={"paragraph_index": idx, "mode": "academic", "extra": "nope"},
    )
    assert bad.status_code == 422
    bad_apply = client.post(
        f"/api/jobs/{job_id2}/apply-ai",
        json={"rewrite_ids": ["x"], "oops": 1},
    )
    assert bad_apply.status_code == 422


def test_quota_session_and_global_429(client, other_client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch)
    monkeypatch.setenv("THESIS_AI_QUOTA_SESSION", "1")
    monkeypatch.setenv("THESIS_AI_QUOTA_IP", "20")
    monkeypatch.setenv("THESIS_AI_QUOTA_GLOBAL", "60")
    job_id, _ = _ready_job(client, tmp_path, "quota.docx")
    idx = _first_body_index(client, job_id)
    first = client.post(f"/api/jobs/{job_id}/rewrite", json={"paragraph_index": idx, "mode": "grammar"})
    assert first.status_code == 200, first.text
    second = client.post(f"/api/jobs/{job_id}/rewrite", json={"paragraph_index": idx, "mode": "grammar"})
    assert second.status_code == 429, second.text

    monkeypatch.setenv("THESIS_AI_QUOTA_SESSION", "20")
    monkeypatch.setenv("THESIS_AI_QUOTA_GLOBAL", "1")
    job_b, _ = _ready_job(other_client, tmp_path, "quota-b.docx")
    idx_b = _first_body_index(other_client, job_b)
    blocked = other_client.post(
        f"/api/jobs/{job_b}/rewrite",
        json={"paragraph_index": idx_b, "mode": "concise"},
    )
    assert blocked.status_code == 429, blocked.text


def test_concurrency_guard_returns_429(client, tmp_path, monkeypatch):
    started = threading.Event()

    def slow(prompt, model):
        started.set()
        time.sleep(1.2)
        return "忙碌測試後的段落。"

    monkeypatch.setattr("app.ai.run_ai", slow)
    monkeypatch.setenv("THESIS_AI_BUSY_WAIT", "0.2")
    job_id, _ = _ready_job(client, tmp_path, "busy.docx")
    idx = _first_body_index(client, job_id)
    results: list[int] = []

    def worker():
        r = client.post(f"/api/jobs/{job_id}/rewrite", json={"paragraph_index": idx, "mode": "academic"})
        results.append(r.status_code)

    t = threading.Thread(target=worker)
    t.start()
    assert started.wait(2)
    busy = client.post(f"/api/jobs/{job_id}/rewrite", json={"paragraph_index": idx, "mode": "academic"})
    t.join(5)
    assert busy.status_code == 429, busy.text
    assert "忙碌" in busy.json()["detail"]
    assert 200 in results


def test_kill_switch_503(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch)
    monkeypatch.setenv("THESIS_AI_ENABLED", "false")
    job_id, _ = _ready_job(client, tmp_path, "off.docx")
    idx = _first_body_index(client, job_id)
    r = client.post(f"/api/jobs/{job_id}/rewrite", json={"paragraph_index": idx, "mode": "academic"})
    assert r.status_code == 503, r.text
    status = client.get("/api/ai/status").json()
    assert status["enabled"] is False
    assert set(status) == {"enabled"}
    assert "model" not in status
    assert "daily_remaining_session" not in status
    assert "daily_remaining_global" not in status
    assert "max_chars" not in status


def test_timeout_handling(client, tmp_path, monkeypatch):
    from app.ai import AiTimeoutError

    def boom(prompt, model):
        raise AiTimeoutError()

    monkeypatch.setattr("app.ai.run_ai", boom)
    job_id, _ = _ready_job(client, tmp_path, "timeout.docx")
    idx = _first_body_index(client, job_id)
    r = client.post(f"/api/jobs/{job_id}/rewrite", json={"paragraph_index": idx, "mode": "academic"})
    assert r.status_code == 504, r.text
    assert "逾時" in r.json()["detail"]


def test_safe_apply_creates_new_file_preserves_original_and_rpr(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch, "這是套用後的新句子。")

    def builder(doc):
        p = doc.add_paragraph()
        run1 = p.add_run("前半句")
        set_run_font(run1, "標楷體", "Times New Roman", 12)
        run1.bold = True
        run2 = p.add_run("後半句")
        set_run_font(run2, "標楷體", "Times New Roman", 12)

    payload = _save_custom_docx(tmp_path / "rpr.docx", builder)
    created = upload(client, payload, "rpr.docx")
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready", "error"})
    original = client.get(f"/api/jobs/{job_id}/download/orig").content
    idx = 0
    paras = client.get(f"/api/jobs/{job_id}/paragraphs").json()["paragraphs"]
    idx = next(p["paragraph_index"] for p in paras if "前半句" in p["text"])
    rewritten = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "academic"},
    )
    assert rewritten.status_code == 200, rewritten.text
    body = rewritten.json()
    assert body["can_apply"] is True
    applied = client.post(
        f"/api/jobs/{job_id}/apply-ai",
        json={"rewrite_ids": [body["rewrite_id"]]},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied"] == 1
    assert applied.json()["download_url"].endswith("/download/fixed")
    orig_after = client.get(f"/api/jobs/{job_id}/download/orig").content
    assert orig_after == original == payload
    grant_single_fix(client, job_id)
    fixed = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert fixed.status_code == 200
    assert fixed.content != original
    doc = Document(io.BytesIO(fixed.content))
    target = None
    for p in doc.paragraphs:
        if "這是套用後的新句子。" in p.text:
            target = p
            break
    assert target is not None
    assert target.runs[0].bold is True
    rpr = target.runs[0]._element.find(qn("w:rPr"))
    assert rpr is not None
    rfonts = rpr.find(qn("w:rFonts"))
    assert rfonts is not None
    assert rfonts.get(qn("w:eastAsia")) == "標楷體"


def _upload_patched(client, tmp_path, name, mutator):
    def builder(doc):
        p = doc.add_paragraph()
        run = p.add_run("含特殊結構的段落文字")
        set_run_font(run, "標楷體", "Times New Roman", 12)

    raw = _save_custom_docx(tmp_path / name, builder)
    patched = _patch_document_xml(raw, mutator)
    created = upload(client, patched, name)
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready", "error"})
    return job_id


def _append_to_first_paragraph(root, xml_snippet: str):
    body = root.find(f"{{{W_NS}}}body")
    para = body.find(f"{{{W_NS}}}p")
    node = etree.fromstring(xml_snippet)
    para.append(node)


def test_apply_refuses_fields_footnotes_equations_tracked_textboxes(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch, "不該被寫回的建議。")
    cases = {
        "field.docx": f'<w:r xmlns:w="{W_NS}"><w:fldChar w:fldCharType="begin"/></w:r>',
        "footnote.docx": f'<w:r xmlns:w="{W_NS}"><w:footnoteReference w:id="1"/></w:r>',
        "math.docx": (
            f'<m:oMath xmlns:m="{M_NS}" xmlns:w="{W_NS}">'
            "<m:r><m:t>x</m:t></m:r></m:oMath>"
        ),
        "tracked.docx": (
            f'<w:ins xmlns:w="{W_NS}" w:id="1" w:author="a" w:date="2020-01-01T00:00:00Z">'
            "<w:r><w:t>修訂</w:t></w:r></w:ins>"
        ),
        "textbox.docx": (
            f'<w:r xmlns:w="{W_NS}"><w:drawing><w:txbxContent>'
            "<w:p><w:r><w:t>方塊</w:t></w:r></w:p>"
            "</w:txbxContent></w:drawing></w:r>"
        ),
    }
    for name, snippet in cases.items():
        job_id = _upload_patched(
            client,
            tmp_path,
            name,
            lambda root, xml=snippet: _append_to_first_paragraph(root, xml),
        )
        paras = client.get(f"/api/jobs/{job_id}/paragraphs")
        assert paras.status_code == 200, paras.text
        target = next(p for p in paras.json()["paragraphs"] if p["text"].strip())
        assert target["can_apply"] is False, name
        rewritten = client.post(
            f"/api/jobs/{job_id}/rewrite",
            json={"paragraph_index": target["paragraph_index"], "mode": "grammar"},
        )
        assert rewritten.status_code == 200, rewritten.text
        assert rewritten.json()["can_apply"] is False
        applied = client.post(
            f"/api/jobs/{job_id}/apply-ai",
            json={"rewrite_ids": [rewritten.json()["rewrite_id"]]},
        )
        assert applied.status_code == 400, applied.text


def test_stale_rewrite_refused(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch, "第一次建議。")
    src = make_bad_docx(tmp_path / "stale.docx")
    created = upload(client, src.read_bytes(), "stale.docx")
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    idx = _first_body_index(client, job_id)
    rewritten = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "academic"},
    )
    assert rewritten.status_code == 200, rewritten.text
    selected = [f["id"] for f in job["findings"] if f["autofixable"]]
    assert selected
    grant_single_fix(client, job_id)
    fix = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert fix.status_code == 200, fix.text
    wait_job(client, job_id, {"fixed"})
    stale = client.post(
        f"/api/jobs/{job_id}/apply-ai",
        json={"rewrite_ids": [rewritten.json()["rewrite_id"]]},
    )
    assert stale.status_code == 409, stale.text
    assert "重新" in stale.json()["detail"]


def test_logs_do_not_contain_thesis_text(client, tmp_path, monkeypatch, caplog):
    _mock_ai(monkeypatch, "AI_OUTPUT_SHOULD_NOT_BE_LOGGED_QQ")

    def builder(doc):
        p = doc.add_paragraph()
        run = p.add_run(SECRET_PARA)
        set_run_font(run, "標楷體", "Times New Roman", 12)

    payload = _save_custom_docx(tmp_path / "secret.docx", builder)
    created = upload(client, payload, "secret.docx")
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready", "error"})
    with caplog.at_level(logging.INFO):
        r = client.post(
            f"/api/jobs/{job_id}/rewrite",
            json={"paragraph_index": 0, "mode": "academic"},
        )
    assert r.status_code == 200, r.text
    joined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert SECRET_PARA not in joined
    assert "AI_OUTPUT_SHOULD_NOT_BE_LOGGED_QQ" not in joined
    assert "請勿出現在日誌" not in joined


def test_delete_job_removes_rewrites(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch)
    job_id, _ = _ready_job(client, tmp_path, "del.docx")
    idx = _first_body_index(client, job_id)
    rewritten = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "academic"},
    )
    assert rewritten.status_code == 200
    from app.db import connect

    n = connect().execute("SELECT COUNT(*) AS n FROM ai_rewrites WHERE job_id = ?", (job_id,)).fetchone()["n"]
    assert n == 1
    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200
    n2 = connect().execute("SELECT COUNT(*) AS n FROM ai_rewrites WHERE job_id = ?", (job_id,)).fetchone()["n"]
    assert n2 == 0
