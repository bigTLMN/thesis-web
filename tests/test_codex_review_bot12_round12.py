from __future__ import annotations

from datetime import datetime, timedelta, timezone

from tests.conftest import make_bad_docx
from tests.test_api import upload, wait_job
from tests.test_codex_review_bot12 import _enable_ecpay, _order_status
from tests.test_codex_review_bot12_round2 import _anon_cookie_headers, _cookie_max_age


def _ready_job(client, tmp_path, name: str = "round12.docx"):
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


def test_recreate_single_fix_does_not_reuse_pending_order_from_other_provider(
    client, tmp_path, monkeypatch
):
    job_id, _job, _original = _ready_job(client, tmp_path, "provider-switch-pending.docx")
    first = _create_single_fix_order(client, job_id)
    assert first["provider"] == "mock"
    assert first["status"] == "pending"

    _enable_ecpay(monkeypatch)
    second_created = client.post("/api/billing/orders", json={"plan_id": "single_fix", "job_id": job_id})
    assert second_created.status_code == 200, second_created.text
    second = second_created.json()

    assert second["id"] != first["id"]
    assert second["provider"] == "ecpay"
    assert second["status"] == "pending"
    assert (second.get("checkout") or {}).get("provider") == "ecpay"

    first_row = _order_row(first["id"])
    assert first_row is not None
    assert first_row["status"] in {"expired", "cancelled"}
    assert first_row["provider"] == "mock"

    pending = _pending_orders_for_job(job_id)
    assert len(pending) == 1
    assert pending[0]["id"] == second["id"]
    assert pending[0]["provider"] == "ecpay"

    monkeypatch.setenv("PAYMENT_PROVIDER", "mock")
    third = _create_single_fix_order(client, job_id)
    assert third["id"] != second["id"]
    assert third["provider"] == "mock"
    second_row = _order_row(second["id"])
    assert second_row is not None
    assert second_row["status"] in {"expired", "cancelled"}
    pending = _pending_orders_for_job(job_id)
    assert len(pending) == 1
    assert pending[0]["id"] == third["id"]
    assert pending[0]["provider"] == "mock"


def test_recreate_single_fix_still_reuses_pending_order_for_same_provider(client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "same-provider-reuse.docx")
    first = _create_single_fix_order(client, job_id)
    second = _create_single_fix_order(client, job_id)
    assert second["id"] == first["id"]
    assert second["provider"] == "mock"
    pending = _pending_orders_for_job(job_id)
    assert len(pending) == 1
    assert pending[0]["id"] == first["id"]


def test_create_order_refreshes_anon_cookie_to_cover_pending_window(client):
    from app.config import ANON_SESSION_DAYS, order_pending_ttl_minutes

    original = client.cookies.get("thesis_anon")
    assert original
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    headers = _anon_cookie_headers(created)
    assert headers, created.headers
    assert original in headers[0]
    max_age = _cookie_max_age(headers[0])
    pending_seconds = order_pending_ttl_minutes() * 60
    buffer_seconds = 24 * 3600
    expected = max(ANON_SESSION_DAYS * 24 * 3600, pending_seconds + buffer_seconds)
    assert max_age is not None
    assert max_age >= expected - 120
    assert client.cookies.get("thesis_anon") == original

    from app.anon import token_hash
    from app.db import connect, row_to_dict

    sess = row_to_dict(
        connect().execute("SELECT * FROM anon_sessions WHERE token_hash = ?", (token_hash(original),)).fetchone()
    )
    assert sess
    expires = datetime.fromisoformat(sess["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    min_expiry = datetime.now(timezone.utc) + timedelta(seconds=expected) - timedelta(minutes=5)
    assert expires >= min_expiry


def test_query_order_refreshes_unpaid_anon_cookie(client):
    from app.config import ANON_SESSION_DAYS

    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    fetched = client.get(f"/api/billing/orders/{created.json()['id']}")
    assert fetched.status_code == 200, fetched.text
    headers = _anon_cookie_headers(fetched)
    assert headers, fetched.headers
    max_age = _cookie_max_age(headers[0])
    assert max_age is not None
    assert max_age >= ANON_SESSION_DAYS * 24 * 3600 - 120


def test_payment_callback_still_does_not_set_anon_cookie_after_unpaid_refresh(client, monkeypatch):
    from tests.test_codex_review_bot12 import _ecpay_notify

    _enable_ecpay(monkeypatch)
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    order = created.json()
    original = client.cookies.get("thesis_anon")
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
    paid = client.post("/api/billing/callback/ecpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _anon_cookie_headers(paid) == []
    assert client.cookies.get("thesis_anon") == original
    assert _order_status(client, order["id"]) == "paid"
