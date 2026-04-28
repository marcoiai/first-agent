#!/usr/bin/env bash
set -euo pipefail

PORT="${PORT:-8010}"

PIDS="$(lsof -t -nP -iTCP:"$PORT" -sTCP:LISTEN | sort -u | tr '\n' ' ')"

if [ -z "${PIDS// /}" ]; then
  echo "No process is listening on port $PORT."
  exit 0
fi

echo "Stopping process(es) on port $PORT: $PIDS"
kill $PIDS

for _ in 1 2 3 4 5; do
  sleep 1
  if ! lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Stopped."
    exit 0
  fi
done

echo "Processes still alive, forcing stop..."
kill -9 $PIDS || true

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Failed to stop all processes on port $PORT."
  exit 1
fi

echo "Force-stopped."
