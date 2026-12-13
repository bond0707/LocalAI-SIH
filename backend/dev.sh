#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
export HOST=127.0.0.1
exec sh ./start.sh
