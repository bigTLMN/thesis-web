from __future__ import annotations

import os
from pathlib import Path

_DEFAULT_ROOT = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get("THESIS_ROOT", str(_DEFAULT_ROOT))).resolve()
DATA_DIR = Path(os.environ.get("THESIS_DATA_DIR", str(ROOT / "data"))).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "app.db"
SECRET_PATH = DATA_DIR / ".secret"
INVITES_PATH = DATA_DIR / "initial_invites.txt"
PROFILES_DIR = ROOT / "profiles"
WEB_DIST = ROOT / "web" / "dist"

HOST = "127.0.0.1"
PORT = 8798

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_ORAL_TEXT_CHARS = 200_000
MAX_ORAL_JSON_REQUEST_BYTES = MAX_ORAL_TEXT_CHARS * 4 + 4096
MAX_PAYMENT_CALLBACK_BYTES = 64 * 1024
MAX_PAYMENT_CALLBACK_FIELDS = 32
PUBLIC_SITE_ORIGIN = "https://thesis.tmfdesk.com"
PUBLIC_SITE_HOME = f"{PUBLIC_SITE_ORIGIN}/"


def public_site_origin() -> str:
    for name in ("THESIS_PUBLIC_ORIGIN", "PUBLIC_SITE_ORIGIN"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value.rstrip("/")
    return PUBLIC_SITE_ORIGIN


def public_site_home() -> str:
    return f"{public_site_origin()}/"


def billing_browser_return_url(provider: str) -> str:
    return f"{public_site_origin()}/api/billing/return/{provider}"


def billing_callback_url(provider: str) -> str:
    return f"{public_site_origin()}/api/billing/callback/{provider}"


def order_pending_ttl_minutes() -> int:
    raw = (os.environ.get("ORDER_PENDING_TTL_MINUTES") or str(ORDER_PENDING_TTL_MINUTES_DEFAULT)).strip()
    try:
        value = int(raw)
    except ValueError:
        return ORDER_PENDING_TTL_MINUTES_DEFAULT
    return value if value > 0 else ORDER_PENDING_TTL_MINUTES_DEFAULT


MAX_ZIP_FILES = 200
MAX_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
MAX_SINGLE_ENTRY_BYTES = 40 * 1024 * 1024

SESSION_COOKIE = "thesis_session"
ANON_COOKIE = "thesis_anon"
CSRF_HEADER = "X-Thesis-CSRF"
SESSION_HOURS = 12
ANON_SESSION_DAYS = 7
COOKIE_SECURE = os.environ.get("THESIS_COOKIE_SECURE", "1") != "0"
AUTH_REQUIRED = os.environ.get("AUTH_REQUIRED", "false").strip().lower() in {"1", "true", "yes", "on"}

LOGIN_FAIL_LIMIT = 5
LOGIN_LOCK_MINUTES = 15
IP_FAIL_LIMIT = 20
IP_WINDOW_MINUTES = 15

FILE_TTL_DAYS = 7
ORDER_PENDING_TTL_MINUTES_DEFAULT = 30
UPLOAD_RATE_LIMIT = 10
UPLOAD_RATE_WINDOW_SEC = 60
UPLOAD_QUOTA_BYTES = 2 * 1024 * 1024 * 1024

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

AI_MAX_CHARS = 2000
AI_MAX_CUSTOM_INSTRUCTION = 300
AI_DEFAULT_BIN = str(Path.home() / ".local" / "bin" / "cursor-agent")
AI_DEFAULT_MODEL = "grok-4.7-medium"
AI_DEFAULT_FALLBACK_MODEL = "auto"
AI_DEFAULT_TIMEOUT = 90
AI_BUSY_WAIT_SEC = 5
AI_QUOTA_SESSION = 20
AI_QUOTA_IP = 20
AI_QUOTA_GLOBAL = 60
AI_SANDBOX_DIR = DATA_DIR / "tmp" / "ai_sandbox"
