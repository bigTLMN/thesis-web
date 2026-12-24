#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
exec "$ROOT/.venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port 8798 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1
