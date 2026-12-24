#!/usr/bin/env python3
"""Delete jobs and files older than 7 days, plus expired anonymous sessions."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(os.environ.get("THESIS_ROOT", str(Path(__file__).resolve().parent.parent))).resolve()
sys.path.insert(0, str(ROOT))

from app.config import DATA_DIR, FILE_TTL_DAYS, UPLOAD_DIR  # noqa: E402
from app.db import connect, immediate_tx, init_db, row_to_dict, tx  # noqa: E402
from app.payments.store import expire_stale_pending_orders, release_job_billing_on_removal  # noqa: E402


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().replace(microsecond=0).isoformat()


def _cutoff_iso() -> str:
    return (_now() - timedelta(days=FILE_TTL_DAYS)).replace(microsecond=0).isoformat()


def _job_is_expired(job: dict, now_iso: str, cutoff_iso: str) -> bool:
    created_at = str(job.get("created_at") or "")
    expires_at = str(job.get("expires_at") or "")
    return created_at < cutoff_iso or expires_at < now_iso


def list_expired_job_ids() -> list[str]:
    now_iso = _now_iso()
    cutoff_iso = _cutoff_iso()
    rows = connect().execute(
        """
        SELECT id FROM jobs
        WHERE created_at < ? OR expires_at < ?
        """,
        (cutoff_iso, now_iso),
    ).fetchall()
    return [row["id"] for row in rows]


def _remove_job_files(job_id: str) -> None:
    directory = UPLOAD_DIR / job_id
    if directory.exists() and directory.is_dir():
        for path in directory.iterdir():
            if path.is_file():
                path.unlink()
        directory.rmdir()


def delete_expired_job_if_eligible(job_id: str) -> bool:
    """Recheck TTL, orders, and entitlements inside BEGIN IMMEDIATE, then delete."""
    now_iso = _now_iso()
    cutoff_iso = _cutoff_iso()
    with immediate_tx() as db:
        expire_stale_pending_orders(db)
        job = row_to_dict(db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
        if not job:
            return False
        if not _job_is_expired(job, now_iso, cutoff_iso):
            return False
        # Past the 7-day retention window: always remove, even with pending orders
        # or a paid single-fix entitlement. Unused paid rights can be rebound later.
        release_job_billing_on_removal(db, job_id)
        db.execute("DELETE FROM findings WHERE job_id = ?", (job_id,))
        db.execute("DELETE FROM ai_rewrites WHERE job_id = ?", (job_id,))
        db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    _remove_job_files(job_id)
    return True


def main() -> int:
    init_db()
    now = _now_iso()
    expire_stale_pending_orders()
    removed = 0
    for job_id in list_expired_job_ids():
        if delete_expired_job_if_eligible(job_id):
            removed += 1
    conn = connect()
    # Orphan upload dirs
    if UPLOAD_DIR.exists():
        known = {r["id"] for r in conn.execute("SELECT id FROM jobs").fetchall()}
        for directory in UPLOAD_DIR.iterdir():
            if directory.is_dir() and directory.name not in known:
                for path in directory.iterdir():
                    if path.is_file():
                        path.unlink()
                directory.rmdir()
    expired_sessions = conn.execute(
        """
        SELECT id FROM anon_sessions
        WHERE expires_at < ?
          AND id NOT IN (
            SELECT owner_id FROM entitlements
            WHERE expires_at IS NULL OR expires_at >= ?
          )
        """,
        (now, now),
    ).fetchall()
    session_ids = [r["id"] for r in expired_sessions]
    removed_sessions = 0
    removed_profiles = 0
    if session_ids:
        placeholders = ",".join("?" for _ in session_ids)
        with tx() as db:
            db.execute(f"DELETE FROM anon_sessions WHERE id IN ({placeholders})", session_ids)
            cur = db.execute(
                f"DELETE FROM profiles WHERE owner_id IN ({placeholders})",
                session_ids,
            )
            removed_profiles = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        removed_sessions = len(session_ids)
    # Profiles whose owner session is already gone.
    with tx() as db:
        cur = db.execute(
            """
            DELETE FROM profiles
            WHERE owner_id IS NOT NULL
              AND owner_id NOT IN (SELECT id FROM anon_sessions)
              AND id NOT IN (SELECT profile_id FROM jobs)
            """
        )
        if cur.rowcount and cur.rowcount > 0:
            removed_profiles += cur.rowcount
    print(
        f"cleanup removed_jobs={removed} removed_sessions={removed_sessions} "
        f"removed_profiles={removed_profiles} data_dir={DATA_DIR}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
