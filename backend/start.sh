#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if [ -x .venv/bin/python ]; then
    exec .venv/bin/python -m open_webui.serve_local
fi
exec python3 -m open_webui.serve_local
