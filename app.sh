#!/bin/sh
# Uruchamia aplikacje (strona + MCP) i otwiera ja w przegladarce: ./app.sh  (Ctrl+C konczy)
cd "$(dirname "$0")" || exit 1
PY=python3
[ -x .venv/bin/python ] && PY=.venv/bin/python
exec "$PY" tools/run_app.py "$@"
