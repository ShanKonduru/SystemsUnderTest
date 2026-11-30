#!/usr/bin/env bash
# Launch the whole PharmacyAssist station and check it works (Linux, macOS, or Git Bash on Windows):
#   1. the digital twin (cabinets, fingerprint, RFID and barcode readers) and the server, in Docker
#   2. quick checks over HTTP (no mouse, no keyboard): both healthy, the server reads the twin, a scan lights the
#      bins (guiding light) and opens nothing, a password sign-in finds the medicine by barcode
#   3. the twin's simulator page in your browser, and (on Windows only) the WinForms touch client
#
#   ./launch_station.sh              everything above
#   ./launch_station.sh --check      only steps 1 and 2 (no browser, no client)
#   ./launch_station.sh --uitests    Windows only: after step 2, run the desktop UI suite against the containers.
#                                    It TAKES THE MOUSE AND KEYBOARD for a few minutes and resets the twin and the
#                                    server to the seed. Needs uitests/.venv (see the README).
#   ./launch_station.sh --down       stop the containers
#
# Needs Docker (running) and curl. Sign in with a finger or a badge in the simulator, or with a user name
# (apatel, mchen, lgarcia) and the password "harbor".
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
TWIN="http://127.0.0.1:8610"
SERVER="http://127.0.0.1:8600"
MODE="${1:-all}"
compose() { docker compose -f "$HERE/docker-compose.yml" "$@"; }
# The UI suite resets both services through their sandbox endpoints, which need a token (localhost only).
export TWIN_SANDBOX_TOKEN="${TWIN_SANDBOX_TOKEN:-local-check}"
export PHARMACY_SANDBOX_TOKEN="${PHARMACY_SANDBOX_TOKEN:-local-check}"
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) WINDOWS=1 ;; *) WINDOWS=0 ;; esac
FAILED=0

say() { echo "[station] $*"; }
die() { echo "[station] $*" >&2; exit 1; }

command -v docker >/dev/null || die "Docker is not installed or not on PATH."
command -v curl >/dev/null || die "curl is not installed."
docker info >/dev/null 2>&1 || die "Docker is not running: start it and try again."

case "$MODE" in
  --down) compose down; exit $? ;;
  all|--check|--uitests) ;;
  *) die "unknown option $MODE (use --check, --uitests or --down)" ;;
esac
[ "$MODE" = "--uitests" ] && [ "$WINDOWS" = 0 ] && die "--uitests needs Windows: the client is a WinForms app."

say "Starting the twin and the server (first run builds the image, about a minute)..."
compose up -d --build --wait || die "The containers did not become healthy: docker compose -f $HERE/docker-compose.yml logs"

# check WHAT EXPECT METHOD URL [BODY] [HEADER]: call the URL; EXPECT is "has:TEXT" or "lacks:TEXT".
LAST=""
check() {
  local what="$1" expect="$2" method="$3" url="$4" body="${5:-}" header="${6:-}"
  local args=(-s -m 10)
  [ -n "$header" ] && args+=(-H "$header")
  [ "$method" = POST ] && args+=(-X POST -H "Content-Type: application/json" -d "$body")
  LAST="$(curl "${args[@]}" "$url")"
  local text="${expect#*:}" found=0
  case "$LAST" in *"$text"*) found=1 ;; esac
  if { [ "${expect%%:*}" = has ] && [ $found = 1 ]; } || { [ "${expect%%:*}" = lacks ] && [ $found = 0 ]; }; then
    echo "  ok    $what"
  else
    echo "  FAIL  $what"
    FAILED=$((FAILED + 1))
  fi
}

echo
say "Checks"
check "twin is healthy" 'has:"cabinets"' GET "$TWIN/healthz"
check "server is healthy" 'has:"status":"ok"' GET "$SERVER/healthz"
# The server's first look at the twin only notes where its event log is; the second reads new events.
curl -s -o /dev/null "$SERVER/api/station/events?since=0"
check "server is connected to the twin" 'has:"twin":"connected"' GET "$SERVER/api/station/events?since=0"
check "barcode scan reaches the twin" 'has:"device":"barcode"' POST "$TWIN/api/devices/barcode" '{"code":"0312345000028"}'
check "guiding light: both Ibuprofen bins lit" 'has:"located":["A-1-2-03","A-3-3-05"]' GET "$TWIN/api/state"
check "locating opens nothing: both cabinets locked" 'lacks:"door":"unlocked"' GET "$TWIN/api/state"
check "server received the scan" 'has:"code":"0312345000028"' GET "$SERVER/api/station/events?since=0"
check "password sign-in (apatel)" 'has:"token"' POST "$SERVER/api/sessions" '{"username":"apatel","password":"harbor"}'
TOKEN="$(printf '%s' "$LAST" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')"
if [ -n "$TOKEN" ]; then
  check "barcode lookup shows the bin" 'has:A-1-2-03' GET "$SERVER/api/medicines?barcode=0312345000028" "" \
    "Authorization: Bearer $TOKEN"
  curl -s -o /dev/null -X DELETE -H "Authorization: Bearer $TOKEN" "$SERVER/api/sessions"
fi
echo
[ "$FAILED" = 0 ] || die "$FAILED check(s) failed. Container logs: docker compose -f $HERE/docker-compose.yml logs"
say "All checks passed: the twin and the server are working."
[ "$MODE" = "--check" ] && exit 0

if [ "$MODE" = "--uitests" ]; then
  [ -x "$HERE/uitests/.venv/Scripts/python.exe" ] || die "uitests/.venv is missing: see \"UI suite\" in the README."
  echo
  say "Running the desktop UI suite in 5 seconds. It takes the mouse and keyboard: hands off."
  sleep 5
  cd "$HERE/uitests" && exec .venv/Scripts/python.exe -m pytest -q --server-url "$SERVER" --twin-url "$TWIN"
fi

open_url() {
  if [ "$WINDOWS" = 1 ]; then cmd.exe //c start "" "$1"
  elif command -v xdg-open >/dev/null; then xdg-open "$1" >/dev/null 2>&1 &
  elif command -v open >/dev/null; then open "$1"
  else say "Open $1 in your browser."
  fi
}
open_url "$TWIN/"
if [ "$WINDOWS" = 1 ]; then
  echo
  say "Building the touch client..."
  cmd.exe //c "$(cygpath -w "$HERE/client/build.bat")" >/dev/null || die "The client did not build: run client\\build.bat to see why."
  "$HERE/client/bin/PharmacyAssist.exe" --server "$SERVER" >/dev/null 2>&1 &
  say "Simulator: $TWIN   Client: PharmacyAssist window   Stop: ./launch_station.sh --down"
  say "Try it: sign in (finger FP-1001 in the simulator, or apatel / harbor), scan a package,"
  echo "          then pick a patient, press Start and tap Cabinet, Section, Drawer, Bin."
else
  say "Simulator: $TWIN   Stop: ./launch_station.sh --down"
  say "The touch client is a Windows app: run launch_station.bat on Windows (or this script in Git Bash) for it."
fi
