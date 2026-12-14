#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
  echo "Missing .venv — run: uv venv .venv --python 3.14 && uv pip install --python .venv/bin/python -r requirements.txt" >&2
  exit 1
fi

if [ ! -f "frontend/dist/index.html" ]; then
  echo "Building frontend/dist..."
  pnpm --dir frontend run build
fi

exec .venv/bin/uvicorn backend.app:app --host 127.0.0.1 --port 4109
