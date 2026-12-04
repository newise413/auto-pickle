#!/usr/bin/env bash
# Register auto-pickle as a systemd *user* service on Linux.
#   ./scripts/install-systemd.sh [ROOT] [--uninstall]
# User services start at login. To keep the bridge alive after logout:
#   sudo loginctl enable-linger "$USER"
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${1:-$(cd "$SCRIPT_DIR/.." && pwd)}"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT="$UNIT_DIR/auto-pickle.service"
NAME="auto-pickle.service"

if [ "${2:-}" = "--uninstall" ] || [ "${1:-}" = "--uninstall" ]; then
  systemctl --user disable --now "$NAME" 2>/dev/null || true
  rm -f "$UNIT"
  systemctl --user daemon-reload || true
  echo "removed $NAME"
  exit 0
fi

PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "no virtualenv at $ROOT/.venv — run ./scripts/install.sh first" >&2; exit 1; }
command -v systemctl >/dev/null || { echo "systemctl not found — this script is for systemd systems" >&2; exit 1; }

mkdir -p "$UNIT_DIR"
sed -e "s|__PYTHON__|$PY|g" -e "s|__ROOT__|$ROOT|g" \
  "$SCRIPT_DIR/../templates/auto-pickle.service" > "$UNIT"

systemctl --user daemon-reload
systemctl --user enable --now "$NAME"

echo "installed $UNIT"
echo "status:  systemctl --user status $NAME"
echo "logs:    journalctl --user -u $NAME -f"
if command -v loginctl >/dev/null; then
  echo "linger:  sudo loginctl enable-linger $USER   (needed to run while logged out)"
fi
