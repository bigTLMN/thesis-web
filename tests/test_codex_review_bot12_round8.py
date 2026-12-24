from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.conftest import grant_season_pass, grant_single_fix, make_bad_docx
from tests.test_api import upload, wait_job

UNLOCK_PANEL = Path(__file__).resolve().parents[1] / "web" / "src" / "UnlockPanel.jsx"


def _parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _make_no_autofix_docx(tmp_path: Path, name: str = "no-autofix.docx") -> Path:
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = make_bad_docx(tmp_path / f"src-{name}")
    dest = tmp_path / name
    rules = load_builtin()
    report = inspect_docx(src, rules, phase="inspect")
    selected = [item["id"] for item in report["findings"] if item.get("autofixable")]
    assert selected
    fix_docx(src, dest, rules, report["findings"], selected)
    after = inspect_docx(dest, rules, phase="inspect")
    assert not any(item.get("autofixable") for item in after["findings"])
    return dest


def _ready_no_autofix_job(client, tmp_path, name: str = "no-autofix.docx"):
    src = _make_no_autofix_docx(tmp_path, name)
    created = upload(client, src.read_bytes(), name)
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    autofixable = [item for item in job.get("findings") or [] if item.get("autofixable")]
    assert not autofixable
    assert job["has_fixed"] is False
    assert job["status"] == "ready"
    return job_id, job, src.read_bytes()


def test_paid_unlock_fix_without_autofixable_findings_downloads_docx(client, tmp_path):
    job_id, job, original = _ready_no_autofix_job(client, tmp_path, "paid-no-autofix.docx")
    unpaid = client.post(f"/api/jobs/{job_id}/unlock-fix")
    assert unpaid.status_code == 402, unpaid.text

    grant_single_fix(client, job_id)
    unlocked = client.post(f"/api/jobs/{job_id}/unlock-fix")
    assert unlocked.status_code == 200, unlocked.text
    body = unlocked.json()
    assert body.get("applied") == 0
    assert body.get("download_url"), body
    assert str(body["download_url"]).endswith("/download/fixed")

    current = body.get("job") or client.get(f"/api/jobs/{job_id}").json()
    assert current["has_fixed"] is True

    dl = client.get(body["download_url"])
    assert dl.status_code == 200, dl.text
    assert dl.content[:2] == b"PK"
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    assert orig.status_code == 200
    assert orig.content == original


def test_season_pass_repurchase_stacks_remaining_days(client):
    from app.payments.plans import season_pass_days

    days = season_pass_days()
    grant_season_pass(client)
    first = client.get("/api/billing/entitlement")
    assert first.status_code == 200, first.text
    first_expires = _parse_iso(first.json()["season_pass"]["expires_at"])

    grant_season_pass(client)
    second = client.get("/api/billing/entitlement")
    assert second.status_code == 200, second.text
    payload = second.json()["season_pass"]
    assert payload["active"] is True
    second_expires = _parse_iso(payload["expires_at"])

    now = datetime.now(timezone.utc)
    stacked = first_expires + timedelta(days=days)
    assert abs((second_expires - stacked).total_seconds()) < 10 * 60
    expected_double = now + timedelta(days=days * 2)
    assert abs((second_expires - expected_double).total_seconds()) < 15 * 60
    assert second_expires > first_expires + timedelta(days=days) - timedelta(minutes=10)


def test_frontend_unlock_panel_allows_purchase_without_autofix_items():
    src = UNLOCK_PANEL.read_text(encoding="utf-8")
    assert "這份文件沒有可自動修復的項目" in src
    assert "disabled={Boolean(busy) || Boolean(payBusy) || !ready}" in src
    assert "autofix" in src.lower() or "可自動修復" in src
