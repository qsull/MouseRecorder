#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
VPY=".venv/bin/python"

if [[ ! -x "$VPY" ]]; then
    echo "Run ./setup.sh first." >&2
    exit 1
fi

if ! "$VPY" -c "import sys" >/dev/null 2>&1; then
    echo "This .venv is unusable or its Python was removed." >&2
    echo "Delete .venv and run ./setup.sh again." >&2
    exit 1
fi

exec "$VPY" tray_recorder.py "$@"
