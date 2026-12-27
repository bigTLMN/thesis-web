from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException

from app.config import order_pending_ttl_minutes
from app.db import connect, immediate_tx, row_to_dict, tx, utcnow
from app.payments.plans import get_plan, public_plans, season_pass_days
from app.payments.provider import get_provider, require_configured_provider, require_provider_ready
from app.worker import get_job


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _now() -> datetime:
    return datetime.now(timezone.utc)


_SETTLED_ORDER_STATUSES = {"paid", "paid_unfulfilled"}
_PAYABLE_ORDER_STATUSES = {"pending", "expired", "cancelled"}
_UNFULFILLED_NOTE = "付款已完成，但原文件已不存在。此單次修復權益可改套用到您的其他文件。"
_PAID_JOB_MISSING_NOTE = "此訂單對應的文件已不存在。"
_USED_NOTE = "此單次修復權益已使用。"
_USED_BIND_DETAIL = "此單次修復權益已使用，無法改套用到其他文件"
_BOUND_BIND_DETAIL = "此權益已套用到其他文件，無法重複使用"


def _job_exists(job_id: str | None, db: Any | None = None) -> bool:
    if not job_id:
        return False
    conn = db if db is not None else connect()
    row = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return row is not None


def _entitlement_for_order(order_id: str | None, db: Any | None = None) -> dict[str, Any] | None:
    if not order_id:
        return None
    conn = db if db is not None else connect()
    return row_to_dict(
        conn.execute("SELECT * FROM entitlements WHERE order_id = ?", (order_id,)).fetchone()
    )


def _entitlement_used(entitlement: dict[str, Any] | None) -> bool:
    return bool(entitlement and entitlement.get("used_at"))


def pending_order_cutoff_iso() -> str:
    cutoff = _now() - timedelta(minutes=order_pending_ttl_minutes())
    return cutoff.replace(microsecond=0).isoformat()


def _has_stale_pending_order(conn: Any, cutoff: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM orders WHERE status = ? AND created_at < ? LIMIT 1",
        ("pending", cutoff),
    ).fetchone()
    return row is not None


def expire_stale_pending_orders(db: Any | None = None) -> int:
    cutoff = pending_order_cutoff_iso()
    sql = "UPDATE orders SET status = ? WHERE status = ? AND created_at < ?"
    params = ("expired", "pending", cutoff)
    if db is not None:
        if not _has_stale_pending_order(db, cutoff):
            return 0
        result = db.execute(sql, params)
        return int(result.rowcount or 0)
    if not _has_stale_pending_order(connect(), cutoff):
        return 0
    with tx() as conn:
        result = conn.execute(sql, params)
        return int(result.rowcount or 0)


def job_has_pending_single_fix(job_id: str) -> bool:
    expire_stale_pending_orders()
    row = connect().execute(
        """
        SELECT id FROM orders
        WHERE job_id = ? AND plan_id = ? AND status = ?
        LIMIT 1
        """,
        (job_id, "single_fix", "pending"),
    ).fetchone()
    return row is not None


def release_job_billing_on_removal(db: Any, job_id: str) -> None:
    expire_stale_pending_orders(db)
    db.execute(
        """
        UPDATE orders
        SET status = ?
        WHERE job_id = ? AND plan_id = ? AND status = ?
        """,
        ("expired", job_id, "single_fix", "pending"),
    )
    entitlements = db.execute(
        """
        SELECT id, order_id, used_at FROM entitlements
        WHERE job_id = ? AND plan_id = ?
        """,
        (job_id, "single_fix"),
    ).fetchall()
    for entitlement in entitlements:
        db.execute("UPDATE entitlements SET job_id = NULL WHERE id = ?", (entitlement["id"],))
        order_id = entitlement["order_id"]
        if order_id and not entitlement["used_at"]:
            db.execute(
                """
                UPDATE orders
                SET status = ?
                WHERE id = ? AND status = ?
                """,
                ("paid_unfulfilled", order_id, "paid"),
            )


def public_order(row: dict[str, Any]) -> dict[str, Any]:
    job_id = row.get("job_id")
    job_missing = False
    note = None
    can_rebind = False
    used_at = None
    if row.get("plan_id") == "single_fix":
        entitlement = _entitlement_for_order(row.get("id"))
        used_at = entitlement.get("used_at") if entitlement else None
        used = _entitlement_used(entitlement)
        job_missing = not _job_exists(job_id) if job_id else row.get("status") in {"paid_unfulfilled", "paid"}
        if used:
            if job_missing:
                note = _USED_NOTE
            can_rebind = False
        elif row.get("status") == "paid_unfulfilled":
            job_missing = True
            note = _UNFULFILLED_NOTE
            can_rebind = entitlement is not None
        elif job_missing and row.get("status") == "paid":
            note = _PAID_JOB_MISSING_NOTE
    return {
        "id": row["id"],
        "plan_id": row["plan_id"],
        "job_id": row["job_id"],
        "amount_twd": row["amount_twd"],
        "status": row["status"],
        "provider": row["provider"],
        "created_at": row["created_at"],
        "paid_at": row["paid_at"],
        "job_missing": job_missing,
        "fulfillment_note": note,
        "can_rebind": can_rebind,
        "used_at": used_at,
    }


def create_order(owner_id: str, plan_id: str, job_id: str | None) -> dict[str, Any]:
    plan = get_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail="不支援的方案")
    if plan.get("requires_job"):
        if not job_id:
            raise HTTPException(status_code=400, detail="單次修復方案需要指定工作")
        job = get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="找不到文件")
        if job.get("session_id") != owner_id:
            raise HTTPException(status_code=403, detail="只能為自己的工作建立單次修復訂單")
    else:
        job_id = None
    chosen = require_configured_provider()
    provider = get_provider(chosen)
    require_provider_ready(provider)
    order_id = uuid.uuid4().hex
    row = {
        "id": order_id,
        "owner_id": owner_id,
        "plan_id": plan_id,
        "job_id": job_id,
        "amount_twd": int(plan["price_twd"]),
        "status": "pending",
        "provider": chosen,
        "provider_trade_no": None,
        "created_at": utcnow(),
        "paid_at": None,
    }
    reused: dict[str, Any] | None = None
    with immediate_tx() as db:
        if plan.get("requires_job"):
            current = row_to_dict(
                db.execute("SELECT id, session_id FROM jobs WHERE id = ?", (job_id,)).fetchone()
            )
            if not current:
                raise HTTPException(status_code=404, detail="找不到文件")
            if current.get("session_id") != owner_id:
                raise HTTPException(status_code=403, detail="只能為自己的工作建立單次修復訂單")
            expire_stale_pending_orders(db)
            existing_rows = db.execute(
                """
                SELECT * FROM orders
                WHERE owner_id = ? AND job_id = ? AND plan_id = ? AND status = ?
                ORDER BY created_at DESC
                """,
                (owner_id, job_id, plan_id, "pending"),
            ).fetchall()
            if existing_rows:
                keep = None
                for item in existing_rows:
                    current = row_to_dict(item)
                    assert current is not None
                    if keep is None and (current.get("provider") or "") == chosen:
                        keep = current
                        continue
                    db.execute(
                        "UPDATE orders SET status = ? WHERE id = ? AND status = ?",
                        ("expired", current["id"], "pending"),
                    )
                if keep is not None:
                    reused = keep
        if reused is None:
            db.execute(
                """
                INSERT INTO orders (
                  id, owner_id, plan_id, job_id, amount_twd, status, provider,
                  provider_trade_no, created_at, paid_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["owner_id"],
                    row["plan_id"],
                    row["job_id"],
                    row["amount_twd"],
                    row["status"],
                    row["provider"],
                    row["provider_trade_no"],
                    row["created_at"],
                    row["paid_at"],
                ),
            )
    source = reused if reused is not None else row
    checkout = provider.create_checkout(source)
    payload = public_order(source)
    payload["checkout"] = checkout
    return payload


def get_order_for_owner(order_id: str, owner_id: str) -> dict[str, Any]:
    expire_stale_pending_orders()
    row = row_to_dict(connect().execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
    if not row or row["owner_id"] != owner_id:
        raise HTTPException(status_code=404, detail="找不到訂單")
    return public_order(row)


def list_orders_for_owner(owner_id: str) -> dict[str, Any]:
    expire_stale_pending_orders()
    rows = connect().execute(
        "SELECT * FROM orders WHERE owner_id = ? ORDER BY created_at DESC",
        (owner_id,),
    ).fetchall()
    return {"orders": [public_order(item) for item in (row_to_dict(row) for row in rows) if item]}


def get_order(order_id: str) -> dict[str, Any] | None:
    expire_stale_pending_orders()
    return row_to_dict(connect().execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())


def cancel_order(order_id: str, owner_id: str) -> dict[str, Any]:
    expire_stale_pending_orders()
    with immediate_tx() as db:
        row = row_to_dict(db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
        if not row or row["owner_id"] != owner_id:
            raise HTTPException(status_code=404, detail="找不到訂單")
        if row["status"] != "pending":
            raise HTTPException(status_code=409, detail="只能取消待付款的訂單")
        db.execute(
            "UPDATE orders SET status = ? WHERE id = ? AND owner_id = ? AND status = ?",
            ("cancelled", order_id, owner_id, "pending"),
        )
    updated = get_order(order_id)
    assert updated is not None
    return public_order(updated)


def grant_paid_order(order_id: str, provider_trade_no: str | None = None) -> dict[str, Any]:
    owner_id = ""
    already_paid = False
    paid_row: dict[str, Any] | None = None
    with immediate_tx() as db:
        row = row_to_dict(db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="找不到訂單")
        owner_id = row["owner_id"]
        if row["status"] in _SETTLED_ORDER_STATUSES:
            already_paid = True
            paid_row = public_order(row)
        elif row["status"] not in _PAYABLE_ORDER_STATUSES:
            raise HTTPException(status_code=409, detail="此訂單目前無法付款")
        else:
            expire_stale_pending_orders(db)
            row = row_to_dict(db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
            assert row is not None
            paid_at = utcnow()
            expires_at = None
            if row["plan_id"] == "season_pass":
                now = _now()
                base = now
                existing_rows = db.execute(
                    "SELECT expires_at FROM entitlements WHERE owner_id = ? AND plan_id = ?",
                    (row["owner_id"], "season_pass"),
                ).fetchall()
                for existing in existing_rows:
                    expires = _parse_iso(existing["expires_at"] if existing is not None else None)
                    if expires is not None and expires > base:
                        base = expires
                expires_at = (base + timedelta(days=season_pass_days())).replace(microsecond=0).isoformat()
            entitlement_job_id = row["job_id"]
            new_status = "paid"
            if row["plan_id"] == "single_fix" and not _job_exists(row.get("job_id"), db):
                new_status = "paid_unfulfilled"
                entitlement_job_id = None
            entitlement_id = uuid.uuid4().hex
            db.execute(
                """
                UPDATE orders
                SET status = ?, paid_at = ?, provider_trade_no = ?
                WHERE id = ? AND status IN (?, ?, ?)
                """,
                (new_status, paid_at, provider_trade_no, order_id, "pending", "expired", "cancelled"),
            )
            try:
                db.execute(
                    """
                    INSERT INTO entitlements (id, owner_id, plan_id, job_id, order_id, expires_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entitlement_id,
                        row["owner_id"],
                        row["plan_id"],
                        entitlement_job_id,
                        order_id,
                        expires_at,
                        paid_at,
                    ),
                )
            except sqlite3.IntegrityError:
                existing = db.execute(
                    "SELECT id FROM entitlements WHERE order_id = ?",
                    (order_id,),
                ).fetchone()
                if not existing:
                    raise
    if already_paid and paid_row is not None:
        return paid_row
    _extend_anon_session_for_entitlement(owner_id)
    updated = get_order(order_id)
    assert updated is not None
    return public_order(updated)


def bind_unfulfilled_single_fix(order_id: str, owner_id: str, job_id: str) -> dict[str, Any]:
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到文件")
    if job.get("session_id") != owner_id:
        raise HTTPException(status_code=403, detail="只能為自己的工作套用單次修復權益")
    with immediate_tx() as db:
        row = row_to_dict(db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
        if not row or row["owner_id"] != owner_id:
            raise HTTPException(status_code=404, detail="找不到訂單")
        if row["plan_id"] != "single_fix" or row["status"] != "paid_unfulfilled":
            raise HTTPException(status_code=409, detail="此訂單目前無法改套用到其他文件")
        current = row_to_dict(
            db.execute("SELECT id, session_id FROM jobs WHERE id = ?", (job_id,)).fetchone()
        )
        if not current:
            raise HTTPException(status_code=404, detail="找不到文件")
        if current.get("session_id") != owner_id:
            raise HTTPException(status_code=403, detail="只能為自己的工作套用單次修復權益")
        entitlement = row_to_dict(
            db.execute(
                "SELECT id, job_id, used_at FROM entitlements WHERE order_id = ?",
                (order_id,),
            ).fetchone()
        )
        if not entitlement:
            raise HTTPException(status_code=409, detail="此訂單目前無法改套用到其他文件")
        if _entitlement_used(entitlement):
            raise HTTPException(status_code=409, detail=_USED_BIND_DETAIL)
        bound_job_id = entitlement.get("job_id")
        if bound_job_id and _job_exists(bound_job_id, db):
            raise HTTPException(status_code=409, detail=_BOUND_BIND_DETAIL)
        updated = db.execute(
            "UPDATE entitlements SET job_id = ? WHERE order_id = ? AND (used_at IS NULL OR used_at = '')",
            (job_id, order_id),
        )
        if updated.rowcount != 1:
            raise HTTPException(status_code=409, detail=_USED_BIND_DETAIL)
        db.execute(
            "UPDATE orders SET job_id = ?, status = ? WHERE id = ? AND status = ?",
            (job_id, "paid", order_id, "paid_unfulfilled"),
        )
    updated = get_order(order_id)
    assert updated is not None
    return public_order(updated)


def _entitlements_for_owner(owner_id: str) -> list[dict[str, Any]]:
    rows = connect().execute(
        "SELECT * FROM entitlements WHERE owner_id = ?",
        (owner_id,),
    ).fetchall()
    return [row_to_dict(r) for r in rows if r is not None]


def _job_single_fix(job_id: str) -> dict[str, Any] | None:
    row = connect().execute(
        "SELECT * FROM entitlements WHERE plan_id = ? AND job_id = ? ORDER BY created_at DESC",
        ("single_fix", job_id),
    ).fetchone()
    return row_to_dict(row)


def paid_entitlement_remaining_seconds(owner_id: str) -> int:
    rows = connect().execute(
        "SELECT plan_id, expires_at FROM entitlements WHERE owner_id = ?",
        (owner_id,),
    ).fetchall()
    now = _now()
    remaining = 0
    perpetual = 10 * 365 * 24 * 3600
    for row in rows:
        item = row_to_dict(row)
        if not item:
            continue
        expires = _parse_iso(item.get("expires_at"))
        if expires is None:
            remaining = max(remaining, perpetual)
            continue
        seconds = int((expires - now).total_seconds())
        if seconds > 0:
            remaining = max(remaining, seconds)
    return remaining


def _extend_anon_session_for_entitlement(owner_id: str) -> None:
    remaining = paid_entitlement_remaining_seconds(owner_id)
    if remaining <= 0:
        return
    from app.config import ANON_SESSION_DAYS

    ttl = max(ANON_SESSION_DAYS * 24 * 3600, remaining)
    expires = (_now() + timedelta(seconds=ttl)).replace(microsecond=0).isoformat()
    with tx() as db:
        db.execute(
            "UPDATE anon_sessions SET expires_at = ? WHERE id = ?",
            (expires, owner_id),
        )


def _active_season_pass(owner_id: str) -> dict[str, Any] | None:
    rows = connect().execute(
        "SELECT * FROM entitlements WHERE owner_id = ? AND plan_id = ? ORDER BY created_at DESC",
        (owner_id, "season_pass"),
    ).fetchall()
    now = _now()
    best: dict[str, Any] | None = None
    best_expires: datetime | None = None
    for row in rows:
        item = row_to_dict(row)
        if not item:
            continue
        expires = _parse_iso(item.get("expires_at"))
        if expires is None:
            return item
        if expires <= now:
            continue
        if best is None or best_expires is None or expires > best_expires:
            best = item
            best_expires = expires
    return best


def mark_single_fix_used(job_id: str) -> None:
    if not job_id:
        return
    with tx() as db:
        db.execute(
            """
            UPDATE entitlements
            SET used_at = ?
            WHERE job_id = ? AND plan_id = ? AND (used_at IS NULL OR used_at = '')
            """,
            (utcnow(), job_id, "single_fix"),
        )


def can_download_fixed(job_id: str, job_owner_id: str) -> bool:
    if _job_single_fix(job_id):
        return True
    return _active_season_pass(job_owner_id) is not None


def can_unlock_oral(owner_id: str) -> bool:
    if _active_season_pass(owner_id):
        return True
    row = connect().execute(
        """
        SELECT entitlements.id FROM entitlements
        JOIN orders ON orders.id = entitlements.order_id
        WHERE entitlements.owner_id = ? AND entitlements.plan_id = ? AND orders.status IN (?, ?)
        LIMIT 1
        """,
        (owner_id, "single_fix", "paid", "paid_unfulfilled"),
    ).fetchone()
    return row is not None


def entitlement_status(owner_id: str, job_id: str | None) -> dict[str, Any]:
    season = _active_season_pass(owner_id)
    single = _job_single_fix(job_id) if job_id else None
    unlocked = bool(single) or season is not None
    if job_id:
        job = get_job(job_id)
        if job:
            unlocked = can_download_fixed(job_id, job["session_id"])
    return {
        "job_id": job_id,
        "can_download_fixed": unlocked if job_id else season is not None,
        "single_fix": bool(single),
        "season_pass": {
            "active": season is not None,
            "expires_at": season.get("expires_at") if season else None,
        },
        "plans": public_plans(),
    }


def payment_required_payload(message: str = "尚未解鎖此功能") -> dict[str, Any]:
    return {
        "detail": message,
        "code": "payment_required",
        "plans": public_plans(),
    }
