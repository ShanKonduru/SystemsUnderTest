#!/usr/bin/env bash
# Harbor Mutual Claims Workbench: install the packages once (npm ci), then launch. Options go to the app (see --help).
set -euo pipefail
cd "$(dirname "$0")"
[ -d node_modules/electron/dist ] || npm ci
exec npx electron . "$@"
