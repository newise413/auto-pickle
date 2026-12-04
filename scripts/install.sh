#!/usr/bin/env bash
# auto-pickle installer for macOS and Linux.
#
#   ./scripts/install.sh                 create .venv, install, init the queue
#   ./scripts/install.sh --browser       also install Playwright's Chromium
#   ./scripts/install.sh --service launchd|systemd   register a background service
#   ./scripts/install.sh --dry-run       print what would happen, change nothing
#
# Safe to re-run: an existing .venv, config.json and queue are kept.
set -euo pipefail

ROOT="${AUTO_PICKLE_ROOT:-$PWD}"
SERVICE="none"
BROWSER="no"
DRY_RUN="no"

usage() {
  sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --root) ROOT="$2"; shift 2 ;;
    --browser) BROWSER="yes"; shift ;;
    --service) SERVICE="$2"; shift 2 ;;
    --dry-run) DRY_RUN="yes"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

log() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
run() {
  if [ "$DRY_RUN" = "yes" ]; then
    printf '    [dry-run] %s\n' "$*"
  else
    "$@"
  fi
}

PYTHON="${AUTO_PICKLE_PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "python3 was not found on PATH. Install Python 3.10+ first: https://www.python.org/downloads/" >&2
  exit 1
fi
if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Python 3.10 or newer is required (found $("$PYTHON" -V 2>&1))." >&2
  exit 1
fi

ROOT="$(cd "$ROOT" && pwd)"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
PIP="$VENV/bin/pip"
CLI="$VENV/bin/auto-pickle"

log "bridge root: $ROOT"
log "python: $("$PYTHON" -V 2>&1)"

if [ ! -x "$PY" ]; then
  log "creating virtual environment in .venv"
  run "$PYTHON" -m venv "$VENV"
else
  log "virtual environment already exists"
fi

log "installing auto-pickle"
run "$PY" -m pip install --upgrade pip
if [ "$BROWSER" = "yes" ]; then
  run "$PIP" install -e "$ROOT[browser]"
  log "downloading Chromium for Playwright"
  run "$PY" -m playwright install chromium
else
  run "$PIP" install -e "$ROOT"
fi

if [ ! -f "$ROOT/config.json" ] && [ -f "$ROOT/config.example.json" ]; then
  log "writing config.json from config.example.json"
  run cp "$ROOT/config.example.json" "$ROOT/config.json"
fi

log "preparing the queue"
run "$CLI" --root "$ROOT" init

case "$SERVICE" in
  launchd)
    log "registering a launchd agent"
    run "$ROOT/scripts/install-launchd.sh" "$ROOT"
    ;;
  systemd)
    log "registering a systemd user service"
    run "$ROOT/scripts/install-systemd.sh" "$ROOT"
    ;;
  none) ;;
  *)
    echo "--service must be launchd, systemd or none (got: $SERVICE)" >&2
    exit 2
    ;;
esac

log "running doctor"
if [ "$DRY_RUN" = "yes" ]; then
  printf '    [dry-run] %s --root %s doctor\n' "$CLI" "$ROOT"
else
  "$CLI" --root "$ROOT" doctor || true
fi

cat <<EOF

Next:
  1. Set your webhook (optional):  echo 'AUTO_PICKLE_WEBHOOK_URL=...' >> .env
  2. Make the queue repository private, then push it.
  3. Queue a first job:
       $CLI --root "$ROOT" submit --kind claude_task --title hello --set prompt='say hello'
  4. Run one tick:
       $CLI --root "$ROOT" run --once
EOF
