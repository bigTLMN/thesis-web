from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from app.config import DATA_DIR, DB_PATH, UPLOAD_DIR

_local = threading.local()
_init_lock = threading.Lock()
_initialized = False


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        _local.conn = conn
    return conn


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


@contextmanager
def immediate_tx() -> Iterator[sqlite3.Connection]:
    conn = connect()
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _table_cols(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _ensure_entitlement_used_at(conn: sqlite3.Connection) -> None:
    cols = _table_cols(conn, "entitlements")
    if cols and "used_at" not in cols:
        conn.execute("ALTER TABLE entitlements ADD COLUMN used_at TEXT")


def _ensure_entitlement_order_unique(conn: sqlite3.Connection) -> None:
    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if "entitlements" not in tables:
        return
    conn.execute(
        """
        DELETE FROM entitlements
        WHERE order_id IS NOT NULL
          AND TRIM(order_id) != ''
          AND rowid NOT IN (
            SELECT keep_rowid FROM (
              SELECT MIN(rowid) AS keep_rowid
              FROM entitlements
              WHERE order_id IS NOT NULL AND TRIM(order_id) != ''
              GROUP BY order_id
            )
          )
        """
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_entitlements_order_id ON entitlements(order_id)"
    )


def _migrate(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS anon_sessions (
          id TEXT PRIMARY KEY,
          token_hash TEXT NOT NULL UNIQUE,
          expires_at TEXT NOT NULL,
          ip TEXT,
          ua TEXT,
          created_at TEXT NOT NULL,
          last_seen TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_anon_sessions_exp ON anon_sessions(expires_at)")
    job_cols = _table_cols(conn, "jobs")
    if job_cols and "session_id" not in job_cols:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.executescript(
            """
            CREATE TABLE jobs_new (
              id TEXT PRIMARY KEY,
              session_id TEXT NOT NULL,
              status TEXT NOT NULL,
              profile_id TEXT NOT NULL,
              orig_name TEXT NOT NULL,
              sha256 TEXT NOT NULL,
              created_at TEXT NOT NULL,
              expires_at TEXT NOT NULL,
              error TEXT,
              preview_json TEXT,
              outline_json TEXT
            );
            """
        )
        owner_col = "user_id" if "user_id" in job_cols else "session_id"
        conn.execute(
            f"""
            INSERT INTO jobs_new (
              id, session_id, status, profile_id, orig_name, sha256,
              created_at, expires_at, error, preview_json, outline_json
            )
            SELECT id, COALESCE({owner_col}, ''), status, profile_id, orig_name, sha256,
                   created_at, expires_at, error, preview_json, outline_json
            FROM jobs
            """
        )
        conn.execute("DROP TABLE jobs")
        conn.execute("ALTER TABLE jobs_new RENAME TO jobs")
        conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_session ON jobs(session_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_profiles_owner ON profiles(owner_id)")
    _ensure_ai_tables(conn)
    _ensure_billing_tables(conn)


def _ensure_ai_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_usage (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          day TEXT NOT NULL,
          session_id TEXT NOT NULL,
          ip TEXT NOT NULL,
          ts TEXT NOT NULL,
          mode TEXT,
          model TEXT,
          chars INTEGER,
          latency_ms INTEGER,
          status TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_usage_day_session ON ai_usage(day, session_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_usage_day_ip ON ai_usage(day, ip)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_rewrites (
          rewrite_id TEXT PRIMARY KEY,
          job_id TEXT NOT NULL,
          session_id TEXT NOT NULL,
          paragraph_index INTEGER NOT NULL,
          mode TEXT NOT NULL,
          model TEXT NOT NULL,
          source_kind TEXT NOT NULL,
          original_text TEXT NOT NULL,
          suggested_text TEXT NOT NULL,
          original_hash TEXT NOT NULL,
          can_apply INTEGER NOT NULL,
          created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_rewrites_job ON ai_rewrites(job_id)")


def _ensure_billing_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (
          id TEXT PRIMARY KEY,
          owner_id TEXT NOT NULL,
          plan_id TEXT NOT NULL,
          job_id TEXT,
          amount_twd INTEGER NOT NULL,
          status TEXT NOT NULL,
          provider TEXT NOT NULL,
          provider_trade_no TEXT,
          created_at TEXT NOT NULL,
          paid_at TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_owner ON orders(owner_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_job ON orders(job_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS entitlements (
          id TEXT PRIMARY KEY,
          owner_id TEXT NOT NULL,
          plan_id TEXT NOT NULL,
          job_id TEXT,
          order_id TEXT,
          expires_at TEXT,
          created_at TEXT NOT NULL,
          used_at TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_entitlements_owner ON entitlements(owner_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_entitlements_job ON entitlements(job_id)")
    _ensure_entitlement_used_at(conn)
    _ensure_entitlement_order_unique(conn)


def init_db() -> None:
    global _initialized
    with _init_lock:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        DATA_DIR.chmod(0o700)
        UPLOAD_DIR.chmod(0o700)
        conn = sqlite3.connect(DB_PATH)
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
              id TEXT PRIMARY KEY,
              display_name TEXT NOT NULL,
              invite_lookup TEXT NOT NULL UNIQUE,
              invite_hash TEXT NOT NULL,
              pin_hash TEXT,
              failed_count INTEGER NOT NULL DEFAULT 0,
              locked_until TEXT,
              created_at TEXT NOT NULL,
              disabled INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS sessions (
              id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL,
              token_hash TEXT NOT NULL UNIQUE,
              csrf_token TEXT NOT NULL,
              expires_at TEXT NOT NULL,
              ip TEXT,
              ua TEXT,
              created_at TEXT NOT NULL,
              FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS login_attempts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              ip TEXT NOT NULL,
              account TEXT,
              ok INTEGER NOT NULL,
              at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS profiles (
              id TEXT PRIMARY KEY,
              owner_id TEXT,
              name TEXT NOT NULL,
              base_id TEXT,
              rules_json TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS jobs (
              id TEXT PRIMARY KEY,
              session_id TEXT NOT NULL,
              status TEXT NOT NULL,
              profile_id TEXT NOT NULL,
              orig_name TEXT NOT NULL,
              sha256 TEXT NOT NULL,
              created_at TEXT NOT NULL,
              expires_at TEXT NOT NULL,
              error TEXT,
              preview_json TEXT,
              outline_json TEXT
            );
            CREATE TABLE IF NOT EXISTS findings (
              id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL,
              severity TEXT NOT NULL,
              category TEXT NOT NULL,
              location_json TEXT NOT NULL,
              message TEXT NOT NULL,
              current_value TEXT,
              expected_value TEXT,
              autofixable INTEGER NOT NULL,
              phase TEXT NOT NULL,
              FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS anon_sessions (
              id TEXT PRIMARY KEY,
              token_hash TEXT NOT NULL UNIQUE,
              expires_at TEXT NOT NULL,
              ip TEXT,
              ua TEXT,
              created_at TEXT NOT NULL,
              last_seen TEXT
            );
            CREATE TABLE IF NOT EXISTS ai_usage (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              day TEXT NOT NULL,
              session_id TEXT NOT NULL,
              ip TEXT NOT NULL,
              ts TEXT NOT NULL,
              mode TEXT,
              model TEXT,
              chars INTEGER,
              latency_ms INTEGER,
              status TEXT
            );
            CREATE TABLE IF NOT EXISTS ai_rewrites (
              rewrite_id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL,
              session_id TEXT NOT NULL,
              paragraph_index INTEGER NOT NULL,
              mode TEXT NOT NULL,
              model TEXT NOT NULL,
              source_kind TEXT NOT NULL,
              original_text TEXT NOT NULL,
              suggested_text TEXT NOT NULL,
              original_hash TEXT NOT NULL,
              can_apply INTEGER NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_attempts_ip ON login_attempts(ip, at);
            CREATE INDEX IF NOT EXISTS idx_anon_sessions_exp ON anon_sessions(expires_at);
            CREATE INDEX IF NOT EXISTS idx_profiles_owner ON profiles(owner_id);
            CREATE INDEX IF NOT EXISTS idx_ai_usage_day_session ON ai_usage(day, session_id);
            CREATE INDEX IF NOT EXISTS idx_ai_usage_day_ip ON ai_usage(day, ip);
            CREATE INDEX IF NOT EXISTS idx_ai_rewrites_job ON ai_rewrites(job_id);
            CREATE TABLE IF NOT EXISTS orders (
              id TEXT PRIMARY KEY,
              owner_id TEXT NOT NULL,
              plan_id TEXT NOT NULL,
              job_id TEXT,
              amount_twd INTEGER NOT NULL,
              status TEXT NOT NULL,
              provider TEXT NOT NULL,
              provider_trade_no TEXT,
              created_at TEXT NOT NULL,
              paid_at TEXT
            );
            CREATE TABLE IF NOT EXISTS entitlements (
              id TEXT PRIMARY KEY,
              owner_id TEXT NOT NULL,
              plan_id TEXT NOT NULL,
              job_id TEXT,
              order_id TEXT,
              expires_at TEXT,
              created_at TEXT NOT NULL,
              used_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_orders_owner ON orders(owner_id);
            CREATE INDEX IF NOT EXISTS idx_orders_job ON orders(job_id);
            CREATE INDEX IF NOT EXISTS idx_entitlements_owner ON entitlements(owner_id);
            CREATE INDEX IF NOT EXISTS idx_entitlements_job ON entitlements(job_id);
            """
        )
        _migrate(conn)
        _ensure_entitlement_used_at(conn)
        _ensure_entitlement_order_unique(conn)
        conn.commit()
        conn.close()
        try:
            DB_PATH.chmod(0o600)
        except FileNotFoundError:
            pass
        _initialized = True


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    return json.loads(text)
