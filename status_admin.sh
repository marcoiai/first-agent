#!/usr/bin/env bash
set -euo pipefail

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8010}"

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Backend appears to be running on port $PORT"
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN
  echo
  echo "Health:"
  curl -sS "http://$HOST:$PORT/health" || true
  echo
else
  echo "Backend is not running on port $PORT"
fi
