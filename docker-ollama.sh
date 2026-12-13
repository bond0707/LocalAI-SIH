#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if [ "$#" -ne 0 ]; then
    echo 'Use docker compose with an approved offline configuration. See docs/OFFLINE.md.' >&2
    exit 2
fi
exec docker compose up -d --no-build --pull never ollama
