from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.conftest import grant_season_pass, grant_single_fix, make_bad_docx
from tests.test_api import upload, wait_job

APP_JSX = Path(__file__).resolve().parents[1] / "web" / "src" / "App.jsx"


def _ready_job(client, tmp_path, name: str = "round11.docx"):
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


def _order_id_for_job(job_id: str) -> str:
    from app.db import connect

    row = connect().execute(
        "SELECT order_id FROM entitlements WHERE job_id = ? AND plan_id = ?",
        (job_id, "single_fix"),
    ).fetchone()
    assert row is not None
    return row["order_id"]


def _expire_job(job_id: str) -> None:
    from app.db import tx

    past = (datetime.now(timezone.utc) - timedelta(days=8)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute(
            "UPDATE jobs SET created_at = ?, expires_at = ? WHERE id = ?",
            (past, past, job_id),
        )


def _use_single_fix(client, job_id: str, job: dict) -> None:
    selected = [item["id"] for item in job.get("findings") or [] if item.get("autofixable")]
    assert selected
    fixed = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert fixed.status_code == 200, fixed.text
    wait_job(client, job_id, {"fixed"})
    downloaded = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert downloaded.status_code == 200, downloaded.text


def test_used_single_fix_cannot_rebind_after_cleanup(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, job, _original = _ready_job(client, tmp_path, "used-cleanup.docx")
    grant_single_fix(client, job_id)
    order_id = _order_id_for_job(job_id)
    _use_single_fix(client, job_id, job)

    _expire_job(job_id)
    cleanup_main()
    assert client.get(f"/api/jobs/{job_id}").status_code == 404

    fetched = client.get(f"/api/billing/orders/{order_id}")
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["status"] != "paid_unfulfilled"
    assert body.get("can_rebind") is not True

    entitlements = _entitlements_for_order(order_id)
    assert len(entitlements) == 1
    assert entitlements[0].get("used_at")

    replacement_id, _job2, _orig = _ready_job(client, tmp_path, "used-rebind.docx")
    bound = client.post(
        f"/api/billing/orders/{order_id}/bind-job",
        json={"job_id": replacement_id},
    )
    assert bound.status_code == 409, bound.text
    entitlement = client.get(f"/api/billing/entitlement?job_id={replacement_id}")
    assert entitlement.json()["can_download_fixed"] is False
    blocked = client.get(f"/api/jobs/{replacement_id}/download/fixed")
    assert blocked.status_code in {402, 404}


def test_unused_paid_single_fix_can_rebind_after_cleanup(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, _job, _original = _ready_job(client, tmp_path, "unused-cleanup.docx")
    grant_single_fix(client, job_id)
    order_id = _order_id_for_job(job_id)

    _expire_job(job_id)
    cleanup_main()
    assert client.get(f"/api/jobs/{job_id}").status_code == 404

    fetched = client.get(f"/api/billing/orders/{order_id}")
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["status"] == "paid_unfulfilled"
    assert body.get("can_rebind") is True

    entitlements = _entitlements_for_order(order_id)
    assert len(entitlements) == 1
    assert not entitlements[0].get("job_id")
    assert not entitlements[0].get("used_at")

    replacement_id, _job2, _orig = _ready_job(client, tmp_path, "unused-rebind.docx")
    bound = client.post(
        f"/api/billing/orders/{order_id}/bind-job",
        json={"job_id": replacement_id},
    )
    assert bound.status_code == 200, bound.text
    entitlement = client.get(f"/api/billing/entitlement?job_id={replacement_id}")
    assert entitlement.json()["can_download_fixed"] is True


def test_used_single_fix_cannot_rebind_after_owner_delete(client, tmp_path):
    job_id, job, _original = _ready_job(client, tmp_path, "used-delete.docx")
    grant_single_fix(client, job_id)
    order_id = _order_id_for_job(job_id)
    _use_single_fix(client, job_id, job)

    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text

    fetched = client.get(f"/api/billing/orders/{order_id}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["status"] != "paid_unfulfilled"
    assert fetched.json().get("can_rebind") is not True

    replacement_id, _job2, _orig = _ready_job(client, tmp_path, "used-delete-rebind.docx")
    bound = client.post(
        f"/api/billing/orders/{order_id}/bind-job",
        json={"job_id": replacement_id},
    )
    assert bound.status_code == 409, bound.text


def test_unused_paid_single_fix_can_rebind_after_owner_delete(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "unused-delete.docx")
    grant_single_fix(client, job_id)
    order_id = _order_id_for_job(job_id)

    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text

    fetched = client.get(f"/api/billing/orders/{order_id}")
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["status"] == "paid_unfulfilled"
    assert body.get("can_rebind") is True

    replacement_id, _job2, _orig = _ready_job(client, tmp_path, "unused-delete-rebind.docx")
    bound = client.post(
        f"/api/billing/orders/{order_id}/bind-job",
        json={"job_id": replacement_id},
    )
    assert bound.status_code == 200, bound.text
    entitlement = client.get(f"/api/billing/entitlement?job_id={replacement_id}")
    assert entitlement.json()["can_download_fixed"] is True


def test_bind_job_cannot_reuse_already_bound_entitlement(client, tmp_path):
    from app.worker import delete_job

    first_id, _job, _original = _ready_job(client, tmp_path, "bind-once-a.docx")
    order = _create_single_fix_order(client, first_id)
    assert delete_job(first_id)
    paid = client.post(f"/api/billing/mock/pay/{order['id']}")
    assert paid.status_code == 200, paid.text

    second_id, _job2, _orig = _ready_job(client, tmp_path, "bind-once-b.docx")
    bound = client.post(
        f"/api/billing/orders/{order['id']}/bind-job",
        json={"job_id": second_id},
    )
    assert bound.status_code == 200, bound.text

    third_id, _job3, _orig3 = _ready_job(client, tmp_path, "bind-once-c.docx")
    rebound = client.post(
        f"/api/billing/orders/{order['id']}/bind-job",
        json={"job_id": third_id},
    )
    assert rebound.status_code == 409, rebound.text
    entitlements = _entitlements_for_order(order["id"])
    assert len(entitlements) == 1
    assert entitlements[0]["job_id"] == second_id
    third_entitlement = client.get(f"/api/billing/entitlement?job_id={third_id}")
    assert third_entitlement.json()["can_download_fixed"] is False


def test_used_paid_unfulfilled_order_cannot_bind(client, tmp_path):
    from app.db import tx

    job_id, job, _original = _ready_job(client, tmp_path, "force-unfulfilled.docx")
    grant_single_fix(client, job_id)
    order_id = _order_id_for_job(job_id)
    _use_single_fix(client, job_id, job)

    with tx() as db:
        db.execute("UPDATE entitlements SET job_id = NULL WHERE order_id = ?", (order_id,))
        db.execute(
            "UPDATE orders SET status = ?, job_id = ? WHERE id = ?",
            ("paid_unfulfilled", job_id, order_id),
        )

    replacement_id, _job2, _orig = _ready_job(client, tmp_path, "force-unfulfilled-rebind.docx")
    bound = client.post(
        f"/api/billing/orders/{order_id}/bind-job",
        json={"job_id": replacement_id},
    )
    assert bound.status_code == 409, bound.text


def test_list_orders_returns_owner_orders_only(client, other_client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "list-orders.docx")
    order = _create_single_fix_order(client, job_id)
    grant_season_pass(client)

    listed = client.get("/api/billing/orders")
    assert listed.status_code == 200, listed.text
    payload = listed.json()
    orders = payload.get("orders") if isinstance(payload, dict) else payload
    assert isinstance(orders, list)
    ids = {item["id"] for item in orders}
    assert order["id"] in ids
    matched = next(item for item in orders if item["id"] == order["id"])
    assert matched["plan_id"] == "single_fix"
    assert matched["status"] == "pending"
    assert matched["job_id"] == job_id
    assert "job_missing" in matched
    assert "can_rebind" in matched
    assert matched["can_rebind"] is False

    other_listed = other_client.get("/api/billing/orders")
    assert other_listed.status_code == 200, other_listed.text
    other_payload = other_listed.json()
    other_orders = other_payload.get("orders") if isinstance(other_payload, dict) else other_payload
    other_ids = {item["id"] for item in other_orders}
    assert order["id"] not in other_ids


def test_list_orders_marks_unused_unfulfilled_as_rebindable(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, _job, _original = _ready_job(client, tmp_path, "list-rebind.docx")
    grant_single_fix(client, job_id)
    order_id = _order_id_for_job(job_id)
    _expire_job(job_id)
    cleanup_main()

    listed = client.get("/api/billing/orders")
    assert listed.status_code == 200, listed.text
    orders = listed.json()["orders"]
    matched = next(item for item in orders if item["id"] == order_id)
    assert matched["status"] == "paid_unfulfilled"
    assert matched["job_missing"] is True
    assert matched["can_rebind"] is True


def test_list_orders_does_not_offer_rebind_for_used_entitlement(client, tmp_path):
    from scripts.cleanup import main as cleanup_main

    job_id, job, _original = _ready_job(client, tmp_path, "list-used.docx")
    grant_single_fix(client, job_id)
    order_id = _order_id_for_job(job_id)
    _use_single_fix(client, job_id, job)
    _expire_job(job_id)
    cleanup_main()

    listed = client.get("/api/billing/orders")
    assert listed.status_code == 200, listed.text
    orders = listed.json()["orders"]
    matched = next(item for item in orders if item["id"] == order_id)
    assert matched["can_rebind"] is False
    assert matched["status"] != "paid_unfulfilled"


def test_get_single_order_route_still_works(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "single-order-route.docx")
    order = _create_single_fix_order(client, job_id)
    fetched = client.get(f"/api/billing/orders/{order['id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["id"] == order["id"]


def test_frontend_persists_order_id_and_lists_orders():
    src = APP_JSX.read_text(encoding="utf-8")
    assert "localStorage" in src or "sessionStorage" in src
    assert "/api/billing/orders" in src
    assert "我的訂單" in src
    assert "bind-job" in src
    start = src.index("async function startCheckout(")
    body = src[start : src.index("async function mockPay(")]
    assert "writeStoredOrderId(order.id)" in body or "localStorage" in body or "sessionStorage" in body
    assert "setPendingOrder(order)" in body
    assert "restoreBillingOrders" in src
