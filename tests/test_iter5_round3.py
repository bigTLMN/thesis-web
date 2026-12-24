from __future__ import annotations

from pathlib import Path

from docx import Document

from tests.conftest import make_bad_docx, set_run_font
from tests.test_api import upload, wait_job


def _add_run(paragraph, text: str) -> None:
    run = paragraph.add_run(text)
    set_run_font(run, "標楷體", "Times New Roman", 12)


def make_diagnostics_docx(path: Path) -> Path:
    doc = Document()
    h1 = doc.add_heading("第一章 緒論", level=1)
    for run in h1.runs:
        set_run_font(run, "標楷體", "Times New Roman", 18)
    p = doc.add_paragraph()
    _add_run(p, "本研究採用 Python 進行分析。")
    cap1 = doc.add_paragraph()
    _add_run(cap1, "圖 1 系統架構")
    cap3 = doc.add_paragraph()
    _add_run(cap3, "圖 3 缺少圖二")
    body = doc.add_paragraph()
    _add_run(body, "如圖 3 所示，結果如下。")
    h2 = doc.add_heading("第二章 方法", level=1)
    for run in h2.runs:
        set_run_font(run, "標楷體", "Times New Roman", 18)
    en = doc.add_paragraph()
    _add_run(en, "Hello world 資料處理")
    t1 = doc.add_paragraph()
    _add_run(t1, "表 1 實驗結果")
    t1b = doc.add_paragraph()
    _add_run(t1b, "表 1 重複表號")
    doc.save(path)
    return path


def test_chapter_word_counts_and_reading_estimates(tmp_path):
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = make_diagnostics_docx(tmp_path / "stats.docx")
    report = inspect_docx(src, load_builtin())
    diagnostics = report["diagnostics"]
    stats = diagnostics["stats"]

    assert stats["cjk_chars"] == 51
    assert stats["en_words"] == 3
    assert stats["total_words"] == stats["cjk_chars"] + stats["en_words"]
    assert stats["total_words"] == 54
    assert stats["non_empty_paragraphs"] == 9
    assert stats["estimated_pages"] == max(1, round(stats["total_words"] / 650))
    assert stats["reading_minutes"] == max(1, round(stats["total_words"] / 400))
    assert stats["estimated_pages"] == 1
    assert stats["reading_minutes"] == 1

    chapters = stats["chapters"]
    assert len(chapters) >= 2
    by_title = {row["title"]: row for row in chapters}
    ch1 = by_title["第一章 緒論"]
    ch2 = by_title["第二章 方法"]
    assert ch1["level"] == 1
    assert ch2["level"] == 1
    assert ch1["start_paragraph"] == 0
    assert ch2["start_paragraph"] == 5
    assert ch1["cjk_chars"] == 32
    assert ch1["en_words"] == 1
    assert ch1["total_words"] == 33
    assert ch1["paragraph_count"] == 5
    assert ch2["cjk_chars"] == 19
    assert ch2["en_words"] == 2
    assert ch2["total_words"] == 21
    assert ch2["paragraph_count"] == 4
    assert 0 <= ch1["pct"] <= 100
    assert 0 <= ch2["pct"] <= 100
    assert abs((ch1["pct"] + ch2["pct"]) - 100) < 0.2


def test_caption_continuity_skips_duplicates_and_ignores_body_refs(tmp_path):
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = make_diagnostics_docx(tmp_path / "captions.docx")
    report = inspect_docx(src, load_builtin())
    captions = report["diagnostics"]["captions"]

    texts = [item["text"] for item in captions["items"]]
    assert any(text.startswith("圖 1") for text in texts)
    assert any(text.startswith("圖 3") for text in texts)
    assert any(text.startswith("表 1 實驗") for text in texts)
    assert any(text.startswith("表 1 重複") for text in texts)
    assert not any("如圖 3 所示" in text for text in texts)
    assert captions["figure_count"] >= 2
    assert captions["table_count"] >= 2

    kinds = {(issue["kind"], issue["series"]) for issue in captions["issues"]}
    assert ("skip", "圖") in kinds
    assert ("duplicate", "表") in kinds
    for issue in captions["issues"]:
        assert issue["kind"] in {"skip", "duplicate"}
        assert issue["series"] in {"圖", "表", "Figure", "Table"}
        assert isinstance(issue["expected"], str) and issue["expected"]
        assert isinstance(issue["found"], str) and issue["found"]
        assert isinstance(issue["paragraph"], int)
        assert isinstance(issue["message"], str) and issue["message"]

    numbering = [f for f in report["findings"] if f["rule_id"] == "caption.numbering_continuity"]
    assert numbering
    assert len(numbering) == len(captions["issues"])
    for finding in numbering:
        assert finding["severity"] == "warn"
        assert finding["autofixable"] is False
        guide = finding.get("manual_guide") or []
        joined = " ".join(guide)
        assert "參考資料" in joined
        assert "插入標號" in joined or "插入題注" in joined
        assert "F9" in joined
        assert "Ctrl+A" in joined


def test_inspect_and_job_detail_include_diagnostics(client, tmp_path):
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = make_diagnostics_docx(tmp_path / "job-diag.docx")
    report = inspect_docx(src, load_builtin())
    for key in ("phase", "findings", "summary", "outline", "preview", "paragraph_count", "health_score"):
        assert key in report
    diagnostics = report["diagnostics"]
    assert "stats" in diagnostics and "captions" in diagnostics
    assert diagnostics["stats"]["total_words"] > 0

    created = upload(client, src.read_bytes(), "job-diag.docx")
    assert created.status_code == 200, created.text
    job = wait_job(client, created.json()["id"], {"ready"})
    assert "diagnostics" in job
    assert job["diagnostics"]["stats"]["total_words"] == report["diagnostics"]["stats"]["total_words"]
    assert job["diagnostics"]["captions"]["issues"]

    fallback = make_bad_docx(tmp_path / "legacy.docx")
    legacy = inspect_docx(fallback, load_builtin())
    assert "diagnostics" in legacy
    assert "stats" in legacy["diagnostics"]
    assert "captions" in legacy["diagnostics"]
