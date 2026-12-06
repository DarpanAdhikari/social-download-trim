#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
PYTHON="${PYTHON:-python3}"
BACKEND_PORT="${EV_PORT:-5005}"
PIDS=()

stop_children() {
  trap - INT TERM EXIT
  if ((${#PIDS[@]})); then
    kill "${PIDS[@]}" 2>/dev/null || true
    wait "${PIDS[@]}" 2>/dev/null || true
  fi
}
trap stop_children INT TERM EXIT

if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "Python 3 was not found. Install Python 3.12 or newer and try again." >&2
  exit 1
fi
if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "Node.js and npm are required for the frontend. Install Node.js 20 or newer, then run ./start.sh again." >&2
  exit 1
fi

PY_VERSION="$($PYTHON -c 'import sys; print(sys.version_info.major * 100 + sys.version_info.minor)')"
if ((PY_VERSION < 312)); then
  echo "Python 3.12 or newer is required. Set PYTHON to a suitable interpreter and retry." >&2
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg is required for MP4 merging, MP3 conversion, and trimming. Install ffmpeg and retry." >&2
  exit 1
fi

if [[ ! -x "$BACKEND/.venv/bin/python" ]]; then
  echo "Creating backend virtual environment..."
  "$PYTHON" -m venv "$BACKEND/.venv"
fi
if ! "$BACKEND/.venv/bin/python" -c 'import fastapi, yt_dlp, uvicorn' >/dev/null 2>&1; then
  echo "Installing Python requirements..."
  "$BACKEND/.venv/bin/python" -m pip install -r "$BACKEND/requirements.txt"
fi

if [[ ! -d "$FRONTEND/node_modules" ]]; then
  echo "Installing frontend requirements..."
  (cd "$FRONTEND" && npm install)
fi

echo "Starting Extract Video"
echo "Frontend: http://localhost:5173"
echo "Backend:  http://127.0.0.1:$BACKEND_PORT"
echo "Press Ctrl+C to stop both servers."
(cd "$BACKEND" && exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT") &
PIDS+=("$!")
(cd "$FRONTEND" && VITE_API_TARGET="http://127.0.0.1:$BACKEND_PORT" exec npm run dev -- --host 127.0.0.1 --port 5173 --strictPort) &
PIDS+=("$!")

# Exit if either server exits; the trap stops its sibling.
wait -n "${PIDS[@]}"
