#!/usr/bin/env bash
# 启动独立运行的气象数智协作系统（Linux / macOS）
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT"

if [ ! -x ".venv/bin/python" ]; then
  python3 -m venv .venv
fi

if ! .venv/bin/python -c "import fastapi, uvicorn, duckdb, xarray, cfgrib" 2>/dev/null; then
  .venv/bin/python -m pip install -r "$SCRIPT_DIR/requirements.txt"
fi

export PYTHONIOENCODING=utf-8
echo "气象数智协作系统： http://127.0.0.1:8765"
exec .venv/bin/python -X utf8 -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8765
