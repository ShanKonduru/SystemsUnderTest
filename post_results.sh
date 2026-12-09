#!/usr/bin/env bash
# Post junit.xml and a build to the V&V workbench. Settings come from the environment
# (VV_API, VV_PRODUCT_ID, VV_TOKEN, VV_ELEMENT_ID, VV_PROTOCOL_ID, VV_PROTOCOL_VERSION, VERSION);
# see tools/post_results.py. Example:
#   ./post_results.sh --artifact dist/refox-sigproc-fw-SE-02-1.0.0.bin --junit junit.xml [--dry-run]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
if [ -x "$here/.venv/bin/python" ]; then py="$here/.venv/bin/python"
elif [ -x "$here/.venv/Scripts/python.exe" ]; then py="$here/.venv/Scripts/python.exe"
else py="$(command -v python3 || command -v python)"; fi
exec "$py" "$here/tools/post_results.py" "$@"
