#!/usr/bin/env bash
# Install user systemd units. Does not touch existing services.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNIT_DIR"
install -m 644 "$ROOT/deploy/thesis-web-user.service" "$UNIT_DIR/thesis-web.service"
install -m 644 "$ROOT/deploy/thesis-web-cleanup.service" "$UNIT_DIR/thesis-web-cleanup.service"
install -m 644 "$ROOT/deploy/thesis-web-cleanup.timer" "$UNIT_DIR/thesis-web-cleanup.timer"
systemctl --user daemon-reload
systemctl --user enable --now thesis-web.service
systemctl --user enable --now thesis-web-cleanup.timer
systemctl --user status thesis-web.service --no-pager
echo "Linger: $(loginctl show-user "$USER" -p Linger)"
