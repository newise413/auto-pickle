#!/usr/bin/env bash
# Start the worker in the foreground with the project virtualenv.
#   ./scripts/run.sh [--once] [extra auto-pickle run flags...]
set -euo pipefail

ROOT="${AUTO_PICKLE_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
PY="$ROOT/.venv/bin/python"

if [ ! -x "$PY" ]; then
  echo "no virtualenv at $ROOT/.venv — run ./scripts/install.sh first" >&2
  exit 1
fi

cd "$ROOT"
exec "$PY" -m auto_pickle --root "$ROOT" run "$@"
