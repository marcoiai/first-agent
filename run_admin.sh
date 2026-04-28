#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
VENV_PYTHON="$BACKEND_DIR/venv/bin/python"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8010}"
RELOAD_ARGS=(--reload)

if [ $# -gt 0 ]; then
  PORT="$1"
  shift
fi

if [ $# -gt 0 ] && [ "$1" = "--no-reload" ]; then
  RELOAD_ARGS=()
  shift
fi

if [ ! -x "$VENV_PYTHON" ]; then
  echo "Backend virtualenv not found at $BACKEND_DIR/venv"
  echo "Create it first with:"
  echo "  cd $BACKEND_DIR"
  echo "  python3 -m venv venv"
  echo "  ./venv/bin/pip install -r requirements.txt"
  exit 1
fi

cd "$BACKEND_DIR"
echo "Starting web admin at http://$HOST:$PORT/admin"
if [ ${#RELOAD_ARGS[@]} -gt 0 ]; then
  exec "$VENV_PYTHON" -m uvicorn app:app "${RELOAD_ARGS[@]}" --host "$HOST" --port "$PORT" "$@"
fi
exec "$VENV_PYTHON" -m uvicorn app:app --host "$HOST" --port "$PORT" "$@"
