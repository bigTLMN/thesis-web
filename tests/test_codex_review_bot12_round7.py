from __future__ import annotations

from pathlib import Path

from tests.conftest import grant_season_pass, grant_single_fix, make_bad_docx
from tests.test_ai import _first_body_index, _mock_ai
from tests.test_api import upload, wait_job

APP_JSX = Path(__file__).resolve().parents[1] / "web" / "src" / "App.jsx"


def _ready_job(client, tmp_path, name: str = "round7.docx"):
    src = make_bad_docx(tmp_path / name)
    created = upload(client, src.read_bytes(), name)
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    return job_id, job, src.read_bytes()


def _plans_from_402(payload: dict) -> dict[str, int]:
    plans = payload.get("plans") or (payload.get("detail") or {}).get("plans")
    assert plans
    return {item["id"]: item["price_twd"] for item in plans}


def test_unpaid_legacy_fix_returns_402_and_does_not_create_fixed_file(client, tmp_path):
    job_id, job, original = _ready_job(client, tmp_path, "unpaid-fix.docx")
    selected = [item["id"] for item in job["findings"] if item.get("autofixable")]
    assert selected
    blocked = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert blocked.status_code == 402, blocked.text
    body = blocked.json()
    prices = _plans_from_402(body)
    assert prices["single_fix"] == 149
    assert prices["season_pass"] == 399
    after = client.get(f"/api/jobs/{job_id}").json()
    assert after["status"] == "ready"
    assert after["has_fixed"] is False
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    report = client.get(f"/api/jobs/{job_id}/download/report")
    assert orig.status_code == 200
    assert orig.content == original
    assert report.status_code == 200
    locked = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert locked.status_code == 402


def test_paid_legacy_fix_succeeds_after_single_fix(client, tmp_path):
    job_id, job, original = _ready_job(client, tmp_path, "paid-fix.docx")
    selected = [item["id"] for item in job["findings"] if item.get("autofixable")]
    grant_single_fix(client, job_id)
    fixed = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert fixed.status_code == 200, fixed.text
    done = wait_job(client, job_id, {"fixed"})
    assert done["has_fixed"] is True
    dl = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK"
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    assert orig.content == original


def test_season_pass_allows_legacy_fix(client, tmp_path):
    grant_season_pass(client)
    job_id, job, _original = _ready_job(client, tmp_path, "season-fix.docx")
    selected = [item["id"] for item in job["findings"] if item.get("autofixable")]
    fixed = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert fixed.status_code == 200, fixed.text
    wait_job(client, job_id, {"fixed"})
    dl = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK"


def test_unpaid_apply_ai_cannot_download_written_docx(client, tmp_path, monkeypatch):
    _mock_ai(monkeypatch, "這是寫回後仍須付費才能下載的句子。")
    job_id, _job, original = _ready_job(client, tmp_path, "unpaid-ai.docx")
    idx = _first_body_index(client, job_id)
    rewritten = client.post(
        f"/api/jobs/{job_id}/rewrite",
        json={"paragraph_index": idx, "mode": "academic"},
    )
    assert rewritten.status_code == 200, rewritten.text
    applied = client.post(
        f"/api/jobs/{job_id}/apply-ai",
        json={"rewrite_ids": [rewritten.json()["rewrite_id"]]},
    )
    assert applied.status_code == 200, applied.text
    blocked = client.get(applied.json()["download_url"])
    assert blocked.status_code == 402, blocked.text
    prices = _plans_from_402(blocked.json())
    assert prices["single_fix"] == 149
    assert prices["season_pass"] == 399
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    assert orig.content == original


def test_frontend_fix_button_guides_unpaid_users_to_unlock():
    src = APP_JSX.read_text(encoding="utf-8")
    start = src.index("async function runFix(")
    body = src[start : src.index("async function removeJob(")]
    assert "isUnlocked()" in body
    assert "requestUnlock()" in body
    assert 'status === 402' in body or "status === 402" in body
    assert "paymentRequiredMessage" in body
    assert "/fix" in body
