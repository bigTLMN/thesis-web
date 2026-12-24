from __future__ import annotations

from datetime import datetime, timedelta, timezone

from tests.conftest import grant_single_fix, make_bad_docx
from tests.test_api import upload, wait_job
from tests.test_codex_review_bot12 import _order_status


def _ready_job(client, tmp_path, name: str = "round10.docx"):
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


def _age_order(order_id: str, minutes: int) -> None:
    from app.db import tx

    past = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute("UPDATE orders SET created_at = ? WHERE id = ?", (past, order_id))


def _job_row(job_id: str):
    from app.db import connect, row_to_dict

    return row_to_dict(connect().execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


def _order_row(order_id: str):
    from app.db import connect, row_to_dict

    return row_to_dict(connect().execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())


def _pending_orders_for_job(job_id: str) -> list[dict]:
    from app.db import connect, row_to_dict

    rows = connect().execute(
        "SELECT * FROM orders WHERE job_id = ? AND plan_id = ? AND status = ?",
        (job_id, "single_fix", "pending"),
    ).fetchall()
    return [item for item in (row_to_dict(row) for row in rows) if item]


def test_expired_pending_order_does_not_block_job_delete(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ORDER_PENDING_TTL_MINUTES", "30")
    job_id, _job, _original = _ready_job(client, tmp_path, "expired-pending-delete.docx")
    order = _create_single_fix_order(client, job_id)
    _age_order(order["id"], 31)

    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text
    assert client.get(f"/api/jobs/{job_id}").status_code == 404

    fetched = client.get(f"/api/billing/orders/{order['id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] == "expired"
    assert fetched.json().get("job_missing") is True


def test_unexpired_pending_order_still_blocks_job_delete(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "fresh-pending-delete.docx")
    _create_single_fix_order(client, job_id)
    blocked = client.delete(f"/api/jobs/{job_id}")
    assert blocked.status_code == 409, blocked.text
    assert client.get(f"/api/jobs/{job_id}").status_code == 200


def test_owner_can_cancel_pending_order_then_delete_job(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "cancel-then-delete.docx")
    order = _create_single_fix_order(client, job_id)

    cancelled = client.post(f"/api/billing/orders/{order['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    payload = cancelled.json()
    order_payload = payload.get("order") or payload
    assert order_payload["status"] == "cancelled"
    assert _order_status(client, order["id"]) == "cancelled"

    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_other_owner_cannot_cancel_pending_order(client, other_client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "cancel-owner.docx")
    order = _create_single_fix_order(client, job_id)
    stolen = other_client.post(f"/api/billing/orders/{order['id']}/cancel")
    assert stolen.status_code == 404, stolen.text
    assert _order_status(client, order["id"]) == "pending"
    blocked = client.delete(f"/api/jobs/{job_id}")
    assert blocked.status_code == 409, blocked.text


def test_cannot_cancel_paid_order(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "cancel-paid.docx")
    paid = grant_single_fix(client, job_id)
    order_id = paid["order"]["id"] if isinstance(paid.get("order"), dict) else None
    if not order_id:
        from app.db import connect

        row = connect().execute(
            "SELECT id FROM orders WHERE job_id = ? AND status = ?",
            (job_id, "paid"),
        ).fetchone()
        assert row is not None
        order_id = row["id"]
    cancelled = client.post(f"/api/billing/orders/{order_id}/cancel")
    assert cancelled.status_code == 409, cancelled.text
    assert _order_status(client, order_id) == "paid"


def test_recreate_single_fix_reuses_unexpired_pending_order(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "reuse-pending.docx")
    first = _create_single_fix_order(client, job_id)
    second = _create_single_fix_order(client, job_id)
    assert second["id"] == first["id"]
    assert second["status"] == "pending"
    pending = _pending_orders_for_job(job_id)
    assert len(pending) == 1
    assert pending[0]["id"] == first["id"]


def test_recreate_after_expired_pending_creates_new_order(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ORDER_PENDING_TTL_MINUTES", "30")
    job_id, _job, _original = _ready_job(client, tmp_path, "reuse-expired.docx")
    first = _create_single_fix_order(client, job_id)
    _age_order(first["id"], 31)
    second = _create_single_fix_order(client, job_id)
    assert second["id"] != first["id"]
    assert second["status"] == "pending"
    assert _order_status(client, first["id"]) == "expired"
    pending = _pending_orders_for_job(job_id)
    assert len(pending) == 1
    assert pending[0]["id"] == second["id"]


def test_owner_can_delete_job_after_single_fix_is_paid(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "paid-delete-r10.docx")
    grant_single_fix(client, job_id)
    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text
    assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_pay_expired_pending_after_job_deleted_marks_paid_unfulfilled(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ORDER_PENDING_TTL_MINUTES", "30")
    job_id, _job, _original = _ready_job(client, tmp_path, "pay-expired.docx")
    order = _create_single_fix_order(client, job_id)
    _age_order(order["id"], 31)
    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text

    paid = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert paid.status_code == 200, paid.text
    fetched = client.get(f"/api/billing/orders/{order['id']}")
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["status"] == "paid_unfulfilled"
    assert body.get("job_missing") is True
    entitlements = _entitlements_for_order(order["id"])
    assert entitlements
    assert all(not item.get("job_id") for item in entitlements)


def test_cleanup_removes_expired_job_with_pending_order(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, _job, _original = _ready_job(client, tmp_path, "cleanup-pending-ttl.docx")
    order = _create_single_fix_order(client, job_id)
    _expire_job(job_id)
    cleanup_main()
    assert _job_row(job_id) is None
    missing = client.get(f"/api/jobs/{job_id}")
    assert missing.status_code == 404

    fetched = client.get(f"/api/billing/orders/{order['id']}")
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["status"] in {"expired", "cancelled"}
    assert body.get("job_missing") is True

    paid = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert paid.status_code == 200, paid.text
    after_pay = client.get(f"/api/billing/orders/{order['id']}")
    assert after_pay.json()["status"] == "paid_unfulfilled"
    entitlements = _entitlements_for_order(order["id"])
    assert entitlements
    assert all(not item.get("job_id") for item in entitlements)


def test_cleanup_removes_expired_paid_single_fix_and_unbinds(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, _job, _original = _ready_job(client, tmp_path, "cleanup-paid-ttl.docx")
    paid = grant_single_fix(client, job_id)
    order_id = (paid.get("order") or {}).get("id")
    if not order_id:
        from app.db import connect

        row = connect().execute(
            "SELECT order_id FROM entitlements WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        assert row is not None
        order_id = row["order_id"]
    _expire_job(job_id)
    cleanup_main()
    assert _job_row(job_id) is None
    assert client.get(f"/api/jobs/{job_id}").status_code == 404

    fetched = client.get(f"/api/billing/orders/{order_id}")
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["status"] == "paid_unfulfilled"
    assert body.get("job_missing") is True
    note = str(body.get("fulfillment_note") or "")
    assert "不存在" in note or "已清除" in note or "已刪除" in note

    entitlements = _entitlements_for_order(order_id)
    assert len(entitlements) == 1
    assert not entitlements[0].get("job_id")

    replacement_id, _job2, _orig = _ready_job(client, tmp_path, "cleanup-rebind.docx")
    bound = client.post(
        f"/api/billing/orders/{order_id}/bind-job",
        json={"job_id": replacement_id},
    )
    assert bound.status_code == 200, bound.text
    entitlement = client.get(f"/api/billing/entitlement?job_id={replacement_id}")
    assert entitlement.json()["can_download_fixed"] is True


def test_cleanup_recheck_skips_job_still_within_retention(client, tmp_path):
    from scripts.cleanup import delete_expired_job_if_eligible

    job_id, _job, _original = _ready_job(client, tmp_path, "recheck-fresh.docx")
    _create_single_fix_order(client, job_id)
    skipped = delete_expired_job_if_eligible(job_id)
    assert skipped is False
    assert _job_row(job_id) is not None
    assert client.get(f"/api/jobs/{job_id}").status_code == 200


def test_cleanup_recheck_unbinds_when_payment_races_with_delete(client, tmp_path):
    from scripts.cleanup import delete_expired_job_if_eligible, list_expired_job_ids

    job_id, _job, _original = _ready_job(client, tmp_path, "recheck-race.docx")
    _expire_job(job_id)
    candidates = list_expired_job_ids()
    assert job_id in candidates

    paid = grant_single_fix(client, job_id)
    order_id = (paid.get("order") or {}).get("id")
    if not order_id:
        from app.db import connect

        row = connect().execute(
            "SELECT order_id FROM entitlements WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        assert row is not None
        order_id = row["order_id"]

    deleted = delete_expired_job_if_eligible(job_id)
    assert deleted is True
    assert _job_row(job_id) is None

    fetched = client.get(f"/api/billing/orders/{order_id}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] == "paid_unfulfilled"
    assert fetched.json().get("job_missing") is True
    entitlements = _entitlements_for_order(order_id)
    assert entitlements
    assert all(not item.get("job_id") for item in entitlements)


def test_cleanup_recheck_expires_pending_created_after_scan(client, tmp_path):
    from scripts.cleanup import delete_expired_job_if_eligible, list_expired_job_ids

    job_id, _job, _original = _ready_job(client, tmp_path, "recheck-pending-race.docx")
    _expire_job(job_id)
    candidates = list_expired_job_ids()
    assert job_id in candidates

    order = _create_single_fix_order(client, job_id)
    deleted = delete_expired_job_if_eligible(job_id)
    assert deleted is True
    assert _job_row(job_id) is None
    row = _order_row(order["id"])
    assert row is not None
    assert row["status"] in {"expired", "cancelled"}
    paid = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "paid_unfulfilled"
