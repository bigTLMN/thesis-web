from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from lxml import etree

from tests.conftest import set_run_font
from tests.test_ai import (
    W_NS,
    _first_body_index,
    _mock_ai,
    _ready_job,
    _save_custom_docx,
    _upload_patched,
    _append_to_first_paragraph,
)
from tests.test_api import upload, wait_job


def test_sandbox_rejects_data_dir_and_keeps_db(monkeypatch):
    from app.config import DATA_DIR, DB_PATH
    from app.ai import sandbox_dir

    canary = DATA_DIR / "canary-keep.txt"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    canary.write_text("keep-me", encoding="utf-8")
    DB_PATH.write_bytes(DB_PATH.read_bytes() if DB_PATH.exists() else b"sqlite-placeholder")
    monkeypatch.setenv("THESIS_AI_SANDBOX", str(DATA_DIR))
    path = sandbox_dir()
    assert path.name == "ai_sandbox"
    assert path.resolve() != DATA_DIR.resolve()
    assert canary.read_text(encoding="utf-8") == "keep-me"
    assert DB_PATH.exists()
    canary.unlink(missing_ok=True)


def test_sandbox_rejects_uploads_and_non_dedicated_names(monkeypatch, tmp_path):
    from app.ai import sandbox_dir
    from app.config import UPLOAD_DIR

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    marker = UPLOAD_DIR / "do-not-delete.txt"
    marker.write_text("uploads", encoding="utf-8")
    monkeypatch.setenv("THESIS_AI_SANDBOX", str(UPLOAD_DIR))
    path = sandbox_dir()
    assert path.name == "ai_sandbox"
    assert marker.read_text(encoding="utf-8") == "uploads"

    other = tmp_path / "not_ai_sandbox"
    other.mkdir()
    junk = other / "file.txt"
    junk.write_text("x", encoding="utf-8")
    monkeypatch.setenv("THESIS_AI_SANDBOX", str(other))
    path2 = sandbox_dir()
    assert path2.name == "ai_sandbox"
    assert junk.read_text(encoding="utf-8") == "x"
    marker.unlink(missing_ok=True)


def test_sandbox_does_not_wipe_existing_root(monkeypatch, tmp_path):
    from app.ai import sandbox_dir

    root = tmp_path / "ai_sandbox"
    root.mkdir()
    leftover = root / "keep.txt"
    leftover.write_text("stay", encoding="utf-8")
    monkeypatch.setenv("THESIS_AI_SANDBOX", str(root))
    path = sandbox_dir()
    assert path.resolve() == root.resolve()
    assert leftover.read_text(encoding="utf-8") == "stay"


def test_bwrap_missing_fails_closed(monkeypatch):
    from app.ai import AiError, _invoke

    monkeypatch.setattr("app.ai.BWRAP_BIN", Path("/nonexistent/bwrap-for-tests"))
    monkeypatch.delenv("THESIS_AI_ALLOW_UNISOLATED", raising=False)
    try:
        _invoke("prompt", "auto")
        raise AssertionError("expected fail closed")
    except AiError as exc:
        assert exc.status_code == 503
        assert "暫時無法使用" in exc.message


def test_unisolated_opt_out_only_when_explicit(monkeypatch):
    from app.ai import allow_unisolated

    monkeypatch.delenv("THESIS_AI_ALLOW_UNISOLATED", raising=False)
    assert allow_unisolated() is False
    monkeypatch.setenv("THESIS_AI_ALLOW_UNISOLATED", "1")
    assert allow_unisolated() is True


def test_hyperlink_paragraph_not_applyable(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch, "不該寫回超連結。")
    snippet = (
        f'<w:hyperlink xmlns:w="{W_NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rId9">'
        "<w:r><w:t>連結文字</w:t></w:r></w:hyperlink>"
    )
    job_id = _upload_patched(
        client,
        tmp_path,
        "hyperlink.docx",
        lambda root: _append_to_first_paragraph(root, snippet),
    )
    paras = client.get(f"/api/jobs/{job_id}/paragraphs").json()["paragraphs"]
    target = next(p for p in paras if p["text"].strip())
    assert target["can_apply"] is False
    assert "超連結" in (target["apply_block_reason"] or "")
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


def test_sdt_paragraph_not_applyable(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch, "不該寫回內容控制項。")
    snippet = (
        f'<w:sdt xmlns:w="{W_NS}">'
        "<w:sdtPr/>"
        "<w:sdtContent><w:r><w:t>控制項文字</w:t></w:r></w:sdtContent>"
        "</w:sdt>"
    )
    job_id = _upload_patched(
        client,
        tmp_path,
        "sdt.docx",
        lambda root: _append_to_first_paragraph(root, snippet),
    )
    paras = client.get(f"/api/jobs/{job_id}/paragraphs").json()["paragraphs"]
    target = next(p for p in paras if p["text"].strip())
    assert target["can_apply"] is False
    assert "內容控制項" in (target["apply_block_reason"] or "")
    rewritten = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": target["paragraph_index"], "mode": "grammar"},
    )
    assert rewritten.status_code == 200
    applied = client.post(
        f"/api/jobs/{job_id}/apply-ai",
        json={"rewrite_ids": [rewritten.json()["rewrite_id"]]},
    )
    assert applied.status_code == 400


def test_apply_aborts_if_written_text_mismatches(tmp_path, monkeypatch):
    from app.engine.apply_ai import apply_rewrites_to_docx, load_document, body_paragraphs
    from app.engine.xmlutil import text_of_paragraph

    def builder(doc):
        p = doc.add_paragraph()
        run = p.add_run("原文段落")
        set_run_font(run, "標楷體", "Times New Roman", 12)

    src = tmp_path / "mismatch.docx"
    _save_custom_docx(src, builder)
    dest = tmp_path / "mismatch-out.docx"

    def bad_replace(paragraph, new_text, **_kwargs):
        texts = paragraph.findall(".//{%s}t" % W_NS)
        if texts:
            texts[0].text = new_text
            extra = etree.SubElement(paragraph, "{%s}r" % W_NS)
            t = etree.SubElement(extra, "{%s}t" % W_NS)
            t.text = "殘留"

    monkeypatch.setattr("app.engine.apply_ai.replace_paragraph_text", bad_replace)
    try:
        apply_rewrites_to_docx(src, dest, [(0, "原文段落", "新文字")])
        raise AssertionError("expected abort")
    except (RuntimeError, ValueError):
        pass
    assert not dest.exists()
    _data, _parts, document, _styles = load_document(src)
    assert text_of_paragraph(body_paragraphs(document)[0]) == "原文段落"


def test_write_docx_uses_unique_temp_names(tmp_path, monkeypatch):
    from app.engine.apply_ai import write_docx, load_document

    def builder(doc):
        doc.add_paragraph("暫存檔名測試")

    src = tmp_path / "tmpname.docx"
    _save_custom_docx(src, builder)
    _data, parts, document, _styles = load_document(src)
    seen: list[str] = []
    real_open = __import__("zipfile").ZipFile

    def tracking_zip(path, *args, **kwargs):
        seen.append(str(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("app.engine.apply_ai.zipfile.ZipFile", tracking_zip)
    dest1 = tmp_path / "out.docx"
    dest2 = tmp_path / "out.docx"
    write_docx(parts, document, dest1)
    # second write to a different dest; names should include unique tokens, not a shared .docx.tmp
    write_docx(parts, document, tmp_path / "out2.docx")
    tmp_names = [Path(p).name for p in seen if str(p).endswith(".tmp") or ".tmp" in Path(p).name]
    assert tmp_names
    assert all(name != "out.docx.tmp" for name in tmp_names)
    assert len(set(tmp_names)) == len(tmp_names)


def test_concurrent_apply_ai_uses_distinct_artifacts(client, tmp_path, monkeypatch):
    from fastapi import HTTPException

    from app.ai_jobs import apply_ai_rewrites
    from app.worker import get_job

    _mock_ai(monkeypatch, "第一次建議文字。")
    job_id, _ = _ready_job(client, tmp_path, "concurrent.docx")
    idx = _first_body_index(client, job_id)
    first = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "academic"},
    )
    assert first.status_code == 200, first.text
    _mock_ai(monkeypatch, "第二次建議文字。")
    second = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "concise"},
    )
    assert second.status_code == 200, second.text

    job = get_job(job_id)
    assert job is not None
    results: list[tuple[int, str]] = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def worker(rewrite_id: str):
        barrier.wait(2)
        try:
            payload = apply_ai_rewrites(
                job=job,
                session_id=job["session_id"],
                rewrite_ids=[rewrite_id],
            )
            item = (200, payload["filename"])
        except HTTPException as exc:
            item = (exc.status_code, str(exc.detail))
        with lock:
            results.append(item)

    t1 = threading.Thread(target=worker, args=(first.json()["rewrite_id"],))
    t2 = threading.Thread(target=worker, args=(second.json()["rewrite_id"],))
    t1.start()
    t2.start()
    t1.join(10)
    t2.join(10)
    codes = sorted(code for code, _ in results)
    assert 200 in codes
    names = [name for code, name in results if code == 200]
    assert names
    assert len(names) == len(set(names))


def test_job_write_lock_serializes_fix_and_apply(client, tmp_path, monkeypatch):
    from app.ai_jobs import apply_ai_rewrites
    from app.worker import get_job, job_write_lock

    _mock_ai(monkeypatch, "鎖定後的建議。")
    src = __import__("tests.conftest", fromlist=["make_bad_docx"]).make_bad_docx(tmp_path / "lock.docx")
    created = upload(client, src.read_bytes(), "lock.docx")
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready"})
    idx = _first_body_index(client, job_id)
    rewritten = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "academic"},
    )
    assert rewritten.status_code == 200
    job = get_job(job_id)
    assert job is not None

    lock = job_write_lock(job_id)
    held = lock.acquire(timeout=1)
    assert held
    started = threading.Event()
    finished = threading.Event()
    status_holder: list[int] = []

    def apply_worker():
        started.set()
        apply_ai_rewrites(
            job=job,
            session_id=job["session_id"],
            rewrite_ids=[rewritten.json()["rewrite_id"]],
        )
        status_holder.append(200)
        finished.set()

    t = threading.Thread(target=apply_worker)
    t.start()
    assert started.wait(2)
    time.sleep(0.3)
    assert not finished.is_set()
    lock.release()
    t.join(10)
    assert finished.is_set()
    assert status_holder == [200]
