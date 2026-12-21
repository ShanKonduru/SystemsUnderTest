#!/bin/sh
# Launches the monitoring API and UI from Git Bash (the system itself is Windows-only:
# MSMQ and Windows services). Options pass through, e.g.  ./start-ui.sh -Port 8080 -Rebuild
# See scripts/Start-UI.ps1 for details.
here="$(cd "$(dirname "$0")" && pwd -W 2>/dev/null || pwd)"
exec powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$here/scripts/Start-UI.ps1" "$@"