#!/usr/bin/env bash
# Register auto-pickle as a per-user launchd agent on macOS.
#   ./scripts/install-launchd.sh [ROOT] [--uninstall]
set -euo pipefail

LABEL="com.auto-pickle.worker"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${1:-$(cd "$SCRIPT_DIR/.." && pwd)}"
UNINSTALL="no"
for arg in "$@"; do
  [ "$arg" = "--uninstall" ] && UNINSTALL="yes"
done

PLIST_DIR="$HOME/Library/LaunchAgents"
PLIST="$PLIST_DIR/$LABEL.plist"
LOG_DIR="$ROOT/logs"
UID_NUM="$(id -u)"

if [ "$UNINSTALL" = "yes" ]; then
  launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null || launchctl unload "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi

PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "no virtualenv at $ROOT/.venv — run ./scripts/install.sh first" >&2; exit 1; }

mkdir -p "$PLIST_DIR" "$LOG_DIR"

sed \
  -e "s|__LABEL__|$LABEL|g" \
  -e "s|__PYTHON__|$PY|g" \
  -e "s|__ROOT__|$ROOT|g" \
  -e "s|__LOG__|$LOG_DIR/worker.log|g" \
  "$SCRIPT_DIR/../templates/com.auto-pickle.worker.plist" > "$PLIST"

# bootout is the modern API; the old unload is kept for older macOS releases.
launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null || launchctl unload "$PLIST" 2>/dev/null || true
if ! launchctl bootstrap "gui/$UID_NUM" "$PLIST" 2>/dev/null; then
  launchctl load -w "$PLIST"
fi

echo "installed $PLIST"
echo "logs:    $LOG_DIR/worker.log"
echo "status:  launchctl print gui/$UID_NUM/$LABEL | head -20"
echo "stop:    $SCRIPT_DIR/install-launchd.sh '$ROOT' --uninstall"
