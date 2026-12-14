#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

if [ ! -x ".venv/bin/python" ] || [ ! -x ".venv/bin/uvicorn" ] || [ ! -x ".venv/bin/bambu-hub" ]; then
  if command -v uv >/dev/null 2>&1; then
    echo "Bootstrapping .venv with uv..."
    [ -d ".venv" ] || uv venv .venv
    uv pip install --python .venv/bin/python -r requirements.txt
    uv pip install --python .venv/bin/python --no-deps -e .
  else
    echo "Bootstrapping .venv with python3 -m venv..."
    [ -d ".venv" ] || python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/pip install --no-deps -e .
  fi
fi

if [ ! -f "frontend/dist/index.html" ]; then
  if command -v pnpm >/dev/null 2>&1; then
    echo "Building frontend/dist with pnpm..."
    if [ ! -d "frontend/node_modules" ]; then
      pnpm --dir frontend install --frozen-lockfile
    fi
    pnpm --dir frontend run build
  elif command -v npm >/dev/null 2>&1; then
    echo "Building frontend/dist with npm..."
    if [ ! -d "frontend/node_modules" ]; then
      npm --prefix frontend install
    fi
    npm --prefix frontend run build
  else
    echo "Warning: frontend/dist/index.html is missing and neither pnpm nor npm is installed; starting API only." >&2
  fi
fi

HOST="${BAMBU_HUB_HOST:-127.0.0.1}"
PORT="${BAMBU_HUB_PORT:-4109}"

echo "=========================================="
echo "  Bambu Hub -> http://${HOST}:${PORT}"
echo "=========================================="

exec .venv/bin/python -m uvicorn backend.app:app --host "${HOST}" --port "${PORT}"
