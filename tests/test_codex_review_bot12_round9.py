from __future__ import annotations

from datetime import datetime, timedelta, timezone

from tests.conftest import grant_single_fix, make_bad_docx
from tests.test_api import upload, wait_job
from tests.test_codex_review_bot12 import (
    _ecpay_notify,
    _enable_ecpay,
    _order_status,
)


def _ready_job(client, tmp_path, name: str = "round9.docx"):
    src = make_bad_docx(tmp_path / name)
    created = upload(client, src.read_bytes(), name)
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    return job_id, job, src.read_bytes()


def _create_single_fix_order(client, job_id: str) -> dict:
    created = client.post("/api/billing/orders", json={"plan_id": "single_fix", "job_id": job_id})
    assert created.status_code == 200, created.text
    return created.json()


def _entitlements_for_order(order_id: str) -> list[dict]:
    from app.db import connect, row_to_dict

    rows = connect().execute(
        "SELECT * FROM entitlements WHERE order_id = ?",
        (order_id,),
    ).fetchall()
    return [item for item in (row_to_dict(row) for row in rows) if item]


def _expire_job(job_id: str) -> None:
    from app.db import tx

    past = (datetime.now(timezone.utc) - timedelta(days=8)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute(
            "UPDATE jobs SET created_at = ?, expires_at = ? WHERE id = ?",
            (past, past, job_id),
        )


def _job_row(job_id: str):
    from app.db import connect, row_to_dict

    return row_to_dict(connect().execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


def test_create_single_fix_order_requires_existing_owned_job(client, other_client, tmp_path):
    missing = client.post(
        "/api/billing/orders",
        json={"plan_id": "single_fix", "job_id": "a" * 32},
    )
    assert missing.status_code == 404, missing.text

    job_id, _job, _original = _ready_job(client, tmp_path, "owned.docx")
    stolen = other_client.post(
        "/api/billing/orders",
        json={"plan_id": "single_fix", "job_id": job_id},
    )
    assert stolen.status_code == 403, stolen.text

    created = _create_single_fix_order(client, job_id)
    assert created["status"] == "pending"
    assert created["job_id"] == job_id


def test_pending_single_fix_blocks_job_delete_until_paid(client, tmp_path):
    job_id, job, _original = _ready_job(client, tmp_path, "pending-delete.docx")
    order = _create_single_fix_order(client, job_id)

    blocked = client.delete(f"/api/jobs/{job_id}")
    assert blocked.status_code == 409, blocked.text
    still_there = client.get(f"/api/jobs/{job_id}")
    assert still_there.status_code == 200, still_there.text

    paid = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "paid"
    entitlement = client.get(f"/api/billing/entitlement?job_id={job_id}")
    assert entitlement.status_code == 200
    assert entitlement.json()["can_download_fixed"] is True

    selected = [item["id"] for item in job["findings"] if item.get("autofixable")]
    assert selected
    unlocked = client.post(f"/api/jobs/{job_id}/unlock-fix")
    assert unlocked.status_code == 200, unlocked.text


def test_pay_after_job_removed_marks_paid_unfulfilled(client, tmp_path):
    from app.worker import delete_job

    job_id, _job, _original = _ready_job(client, tmp_path, "removed-before-pay.docx")
    order = _create_single_fix_order(client, job_id)
    assert delete_job(job_id)
    assert client.get(f"/api/jobs/{job_id}").status_code == 404

    paid = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert paid.status_code == 200, paid.text
    fetched = client.get(f"/api/billing/orders/{order['id']}")
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["status"] == "paid_unfulfilled"
    assert body.get("job_missing") is True
    note = str(body.get("fulfillment_note") or body.get("detail") or "")
    assert "不存在" in note or "已刪除" in note or "無法" in note

    entitlements = _entitlements_for_order(order["id"])
    assert entitlements
    assert all(item.get("job_id") != job_id for item in entitlements)
    assert all(not item.get("job_id") for item in entitlements)

    replay = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert replay.status_code == 200, replay.text
    assert _order_status(client, order["id"]) == "paid_unfulfilled"
    assert len(_entitlements_for_order(order["id"])) == 1


def test_unfulfilled_single_fix_can_bind_to_another_job(client, tmp_path):
    from app.worker import delete_job

    first_id, _job, _original = _ready_job(client, tmp_path, "gone-job.docx")
    order = _create_single_fix_order(client, first_id)
    assert delete_job(first_id)
    paid = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "paid_unfulfilled"

    second_id, second_job, _orig = _ready_job(client, tmp_path, "replacement.docx")
    bound = client.post(
        f"/api/billing/orders/{order['id']}/bind-job",
        json={"job_id": second_id},
    )
    assert bound.status_code == 200, bound.text
    payload = bound.json()
    order_payload = payload.get("order") or payload
    assert order_payload["status"] == "paid"
    assert order_payload["job_id"] == second_id

    entitlements = _entitlements_for_order(order["id"])
    assert len(entitlements) == 1
    assert entitlements[0]["job_id"] == second_id
    entitlement = client.get(f"/api/billing/entitlement?job_id={second_id}")
    assert entitlement.json()["can_download_fixed"] is True
    unlocked = client.post(f"/api/jobs/{second_id}/unlock-fix")
    assert unlocked.status_code == 200, unlocked.text
    assert second_job["status"] == "ready"


def test_ecpay_callback_after_job_removed_does_not_grant_missing_job(client, tmp_path, monkeypatch):
    from app.worker import delete_job

    _enable_ecpay(monkeypatch)
    job_id, _job, _original = _ready_job(client, tmp_path, "callback-missing.docx")
    order = _create_single_fix_order(client, job_id)
    assert delete_job(job_id)

    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
    notified = client.post("/api/billing/callback/ecpay", data=payload)
    assert notified.status_code == 200, notified.text
    fetched = client.get(f"/api/billing/orders/{order['id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] == "paid_unfulfilled"
    entitlements = _entitlements_for_order(order["id"])
    assert entitlements
    assert all(item.get("job_id") != job_id for item in entitlements)


def test_cleanup_removes_expired_job_with_pending_single_fix_order(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, _job, _original = _ready_job(client, tmp_path, "cleanup-pending.docx")
    order = _create_single_fix_order(client, job_id)
    _expire_job(job_id)
    cleanup_main()
    assert _job_row(job_id) is None
    missing = client.get(f"/api/jobs/{job_id}")
    assert missing.status_code == 404
    fetched = client.get(f"/api/billing/orders/{order['id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json().get("job_missing") is True


def test_cleanup_removes_expired_job_with_single_fix_entitlement(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, _job, _original = _ready_job(client, tmp_path, "cleanup-entitled.docx")
    grant_single_fix(client, job_id)
    _expire_job(job_id)
    cleanup_main()
    assert _job_row(job_id) is None
    missing = client.get(f"/api/jobs/{job_id}")
    assert missing.status_code == 404
    from app.db import connect

    row = connect().execute(
        "SELECT order_id, job_id FROM entitlements WHERE plan_id = ?",
        ("single_fix",),
    ).fetchone()
    assert row is not None
    assert not row["job_id"]
    fetched = client.get(f"/api/billing/orders/{row['order_id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] == "paid_unfulfilled"
    assert fetched.json().get("job_missing") is True


def test_cleanup_still_removes_expired_job_without_order_or_entitlement(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, _job, _original = _ready_job(client, tmp_path, "cleanup-plain.docx")
    _expire_job(job_id)
    cleanup_main()
    assert _job_row(job_id) is None
    missing = client.get(f"/api/jobs/{job_id}")
    assert missing.status_code == 404


def test_owner_can_delete_job_after_single_fix_is_paid(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "paid-delete.docx")
    grant_single_fix(client, job_id)
    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
