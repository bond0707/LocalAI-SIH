#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if [ "$#" -ne 0 ]; then
    echo 'Use docker compose with an approved offline configuration. See docs/OFFLINE.md.' >&2
    exit 2
fi
echo 'Stage verified model files offline, then restart the stack. See docs/OFFLINE.md.' >&2
exit 1
