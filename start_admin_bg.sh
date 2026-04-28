#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
VENV_PYTHON="$BACKEND_DIR/venv/bin/python"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8010}"
LOG_FILE="$BACKEND_DIR/admin-${PORT}.log"

if [ ! -x "$VENV_PYTHON" ]; then
  echo "Backend virtualenv not found at $BACKEND_DIR/venv"
  echo "Create it with:"
  echo "  cd $BACKEND_DIR"
  echo "  python3 -m venv venv"
  echo "  ./venv/bin/pip install -r requirements.txt"
  exit 1
fi

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use."
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN
  echo "Backend URL: http://$HOST:$PORT/admin"
  exit 0
fi

cd "$BACKEND_DIR"
nohup "$VENV_PYTHON" -m uvicorn app:app --host "$HOST" --port "$PORT" >"$LOG_FILE" 2>&1 &

for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 1
  if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Backend started on http://$HOST:$PORT/admin"
    echo "Log file: $LOG_FILE"
    lsof -nP -iTCP:"$PORT" -sTCP:LISTEN
    exit 0
  fi
done

echo "Backend failed to start. Last log lines:"
if [ -f "$LOG_FILE" ]; then
  tail -n 50 "$LOG_FILE"
fi
exit 1
