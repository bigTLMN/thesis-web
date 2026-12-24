from __future__ import annotations

import re

from tests.conftest import grant_single_fix, make_bad_docx
from tests.test_api import upload, wait_job

CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _has_traditional_chinese(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def test_non_autofixable_findings_carry_traditional_chinese_manual_guide(tmp_path):
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = make_bad_docx(tmp_path / "manual-guide.docx")
    report = inspect_docx(src, load_builtin())
    manual = [f for f in report["findings"] if not f.get("autofixable")]
    assert manual, "expected at least one non-autofixable finding"
    for finding in manual:
        guide = finding.get("manual_guide")
        assert isinstance(guide, list), finding.get("rule_id")
        assert 2 <= len(guide) <= 3, finding.get("rule_id")
        assert all(isinstance(step, str) and step.strip() for step in guide)
        assert any(_has_traditional_chinese(step) for step in guide), finding.get("rule_id")

    for finding in report["findings"]:
        if finding.get("autofixable"):
            assert finding.get("manual_guide") in (None, []), finding.get("rule_id")


def test_job_detail_exposes_manual_guide_on_non_autofixable_findings(client, tmp_path):
    src = make_bad_docx(tmp_path / "job-guide.docx")
    created = upload(client, src.read_bytes(), "job-guide.docx")
    assert created.status_code == 200, created.text
    job = wait_job(client, created.json()["id"], {"ready"})
    manual = [f for f in job["findings"] if not f.get("autofixable")]
    assert manual
    for finding in manual:
        guide = finding.get("manual_guide")
        assert isinstance(guide, list) and guide
        assert any(_has_traditional_chinese(step) for step in guide)


def test_fix_returns_before_after_summary(client, tmp_path):
    src = make_bad_docx(tmp_path / "fix-summary.docx")
    created = upload(client, src.read_bytes(), "fix-summary.docx")
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    before_score = job["health_score"]["score"]
    selected = [f["id"] for f in job["findings"] if f.get("autofixable")]
    assert selected

    grant_single_fix(client, job_id)
    r = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload.get("ok") is True
    assert "status" in payload
    summary = payload.get("fix_summary")
    assert summary, payload

    for key in (
        "before_score",
        "after_score",
        "score_delta",
        "applied_count",
        "fixed_count",
        "remaining_count",
        "remaining_manual_count",
        "after_health_score",
    ):
        assert key in summary, key

    assert isinstance(summary["before_score"], int)
    assert isinstance(summary["after_score"], int)
    assert isinstance(summary["score_delta"], int)
    assert summary["before_score"] == before_score
    assert summary["after_score"] >= summary["before_score"]
    assert summary["score_delta"] == summary["after_score"] - summary["before_score"]
    assert summary["applied_count"] == len(selected)
    assert summary["remaining_manual_count"] >= 0
    assert summary["remaining_count"] >= summary["remaining_manual_count"]
    after_health = summary["after_health_score"]
    assert isinstance(after_health, dict)
    assert after_health["score"] == summary["after_score"]

    done = wait_job(client, job_id, {"fixed"})
    assert done["status"] == "fixed"
    assert done["health_score"]["score"] == summary["after_score"]
    stored = done.get("fix_summary")
    assert stored
    assert stored["after_score"] == summary["after_score"]
    leftover_manual = [f for f in done["findings"] if not f.get("autofixable")]
    assert summary["remaining_manual_count"] == len(leftover_manual)
    for finding in leftover_manual:
        guide = finding.get("manual_guide")
        assert isinstance(guide, list) and guide
        assert any(_has_traditional_chinese(step) for step in guide)
