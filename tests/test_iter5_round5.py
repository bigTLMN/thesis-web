from __future__ import annotations

from tests.conftest import grant_single_fix
from tests.test_api import wait_job


def _ready_demo(client, payload=None):
    created = client.post("/api/jobs/demo", json=payload if payload is not None else {})
    assert created.status_code in {200, 201}, created.text
    body = created.json()
    job_id = body["id"]
    assert len(job_id) == 32
    job = body
    if job.get("status") not in {"ready", "fixed"}:
        job = wait_job(client, job_id, {"ready"})
    assert job["status"] == "ready"
    return job_id, job


def test_demo_job_inspects_with_expected_signals(client):
    job_id, job = _ready_demo(client)
    assert job["id"] == job_id
    assert job["orig_name"] == "示範碩士論文_深度學習光學檢測.docx"
    assert job["profile_id"] == "tw-thesis-default"
    score = (job.get("health_score") or {}).get("score")
    assert isinstance(score, int)
    assert score < 95
    chapters = ((job.get("diagnostics") or {}).get("stats") or {}).get("chapters") or []
    assert len(chapters) >= 3
    issues = ((job.get("diagnostics") or {}).get("captions") or {}).get("issues") or []
    assert any(item.get("kind") == "skip" and item.get("series") == "圖" for item in issues)
    paras = client.get(f"/api/jobs/{job_id}/paragraphs")
    assert paras.status_code == 200, paras.text
    paragraphs = paras.json()["paragraphs"]
    assert any(item.get("writable") is False for item in paragraphs)


def test_demo_job_one_click_fix_improves_health(client):
    job_id, job = _ready_demo(client)
    before = int((job.get("health_score") or {}).get("score") or 0)
    selected = [item["id"] for item in job.get("findings") or [] if item.get("autofixable")]
    assert selected
    grant_single_fix(client, job_id)
    fixed = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert fixed.status_code == 200, fixed.text
    after_job = wait_job(client, job_id, {"fixed"})
    after = int((after_job.get("health_score") or {}).get("score") or 0)
    summary = after_job.get("fix_summary") or {}
    if summary:
        assert int(summary.get("after_score") or after) > int(summary.get("before_score") or before)
    assert after > before


def test_demo_job_delete_returns_404(client):
    job_id, _job = _ready_demo(client)
    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text
    missing = client.get(f"/api/jobs/{job_id}")
    assert missing.status_code == 404
