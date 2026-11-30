@echo off
rem Launch the whole PharmacyAssist station and check it works:
rem   1. the digital twin (cabinets, fingerprint, RFID and barcode readers) and the server, in Docker
rem   2. quick checks over HTTP (no mouse, no keyboard): both healthy, the server reads the twin,
rem      a scan lights the bins (guiding light) and opens nothing, a password sign-in finds the medicine by barcode
rem   3. the twin's simulator page in your browser, and the WinForms touch client on this desktop
rem
rem   launch_station.bat              everything above
rem   launch_station.bat --check      only steps 1 and 2 (no browser, no client)
rem   launch_station.bat --uitests    after step 2, run the desktop UI suite against the containers.
rem                                   It TAKES THE MOUSE AND KEYBOARD for a few minutes and resets the
rem                                   twin and the server to the seed. Needs uitests\.venv (see the README).
rem   launch_station.bat --down       stop the containers
rem
rem Needs Docker Desktop (running) and Windows 10 or later (curl.exe). Sign in with a finger or a badge in
rem the simulator, or with a user name (apatel, mchen, lgarcia) and the password "harbor".
setlocal EnableDelayedExpansion
set "HERE=%~dp0"
set "COMPOSE=docker compose -f "%HERE%docker-compose.yml""
set "TWIN=http://127.0.0.1:8610"
set "SERVER=http://127.0.0.1:8600"
set "MODE=all"
if /I "%~1"=="--check" set "MODE=check"
if /I "%~1"=="--uitests" set "MODE=uitests"
if /I "%~1"=="--down" set "MODE=down"
rem The UI suite resets both services through their sandbox endpoints, which need a token (localhost only).
if not defined TWIN_SANDBOX_TOKEN set "TWIN_SANDBOX_TOKEN=local-check"
if not defined PHARMACY_SANDBOX_TOKEN set "PHARMACY_SANDBOX_TOKEN=local-check"
set "FAILED=0"
set "OUT=%TEMP%\pharmacy-station-%RANDOM%.json"

where docker >nul 2>nul || (echo [station] Docker is not installed or not on PATH. 1>&2 & exit /b 1)
docker info >nul 2>nul || (echo [station] Docker is not running: start Docker Desktop and try again. 1>&2 & exit /b 1)

if "%MODE%"=="down" (
    %COMPOSE% down
    exit /b !errorlevel!
)

echo [station] Starting the twin and the server (first run builds the image, about a minute)...
%COMPOSE% up -d --build --wait
if errorlevel 1 (echo [station] The containers did not become healthy: %COMPOSE% logs 1>&2 & exit /b 1)

echo.
echo [station] Checks
rem Each check: BODY (for a POST) and WANT (text the response must contain) are set first, in variables,
rem because CALL would split a JSON argument at its commas. In both, a quote is written \".
set "BODY=" & set "WANT=\"cabinets\"" & call :expect "twin is healthy" GET "%TWIN%/healthz"
set "WANT=\"status\":\"ok\"" & call :expect "server is healthy" GET "%SERVER%/healthz"
rem The server's first look at the twin only notes where its event log is; the second reads new events.
curl -s -o nul "%SERVER%/api/station/events?since=0"
set "WANT=\"twin\":\"connected\"" & call :expect "server is connected to the twin" GET "%SERVER%/api/station/events?since=0"
set "BODY={\"code\":\"0312345000028\"}" & set "WANT=\"device\":\"barcode\""
call :expect "barcode scan reaches the twin" POST "%TWIN%/api/devices/barcode"
set "WANT=\"located\":[\"A-1-2-03\",\"A-3-3-05\"]"
call :expect "guiding light: both Ibuprofen bins lit" GET "%TWIN%/api/state"
set "WANT=\"door\":\"unlocked\""
call :expect_not "locating opens nothing: both cabinets locked" GET "%TWIN%/api/state"
set "WANT=\"code\":\"0312345000028\"" & call :expect "server received the scan" GET "%SERVER%/api/station/events?since=0"
set "BODY={\"username\":\"apatel\",\"password\":\"harbor\"}" & set "WANT=\"token\""
call :expect "password sign-in (apatel)" POST "%SERVER%/api/sessions"
set "TOKEN="
for /f tokens^=4^ delims^=^" %%t in ('type "%OUT%"') do if not defined TOKEN set "TOKEN=%%t"
if defined TOKEN (
    set "AUTH=Authorization: Bearer !TOKEN!" & set "WANT=A-1-2-03"
    call :expect "barcode lookup shows the bin" GET "%SERVER%/api/medicines?barcode=0312345000028"
    curl -s -o nul -X DELETE -H "!AUTH!" "%SERVER%/api/sessions"
    set "AUTH="
)
del "%OUT%" >nul 2>nul
echo.
if not "%FAILED%"=="0" (
    echo [station] %FAILED% check^(s^) failed. Container logs: %COMPOSE% logs 1>&2
    exit /b 1
)
echo [station] All checks passed: the twin and the server are working.
if "%MODE%"=="check" exit /b 0

if "%MODE%"=="uitests" (
    if not exist "%HERE%uitests\.venv\Scripts\python.exe" (
        echo [station] uitests\.venv is missing: see "UI suite" in the README. 1>&2
        exit /b 1
    )
    echo.
    echo [station] Running the desktop UI suite in 5 seconds. It takes the mouse and keyboard: hands off.
    timeout /t 5 /nobreak >nul
    pushd "%HERE%uitests"
    .venv\Scripts\python -m pytest -q --server-url %SERVER% --twin-url %TWIN%
    set "RC=!errorlevel!"
    popd
    exit /b !RC!
)

echo.
echo [station] Building the touch client...
call "%HERE%client\build.bat" >nul
if errorlevel 1 (echo [station] The client did not build: run client\build.bat to see why. 1>&2 & exit /b 1)
start "" "%TWIN%/" <nul >nul 2>nul
start "" "%HERE%client\bin\PharmacyAssist.exe" --server %SERVER% <nul >nul 2>nul
echo [station] Simulator: %TWIN%   Client: PharmacyAssist window   Stop: launch_station.bat --down
echo [station] Try it: sign in (finger FP-1001 in the simulator, or apatel / harbor), scan a package,
echo           then pick a patient, press Start and tap Cabinet, Section, Drawer, Bin.
exit /b 0

rem :expect "what" METHOD URL  -- call the URL (POST sends BODY), then look for WANT in the response.
rem :expect_not is the same, but WANT must NOT be in it.
:expect
call :fetch %2 %3
findstr /l /c:"!WANT!" "%OUT%" >nul 2>nul
if errorlevel 1 (call :result FAIL %1) else (call :result ok %1)
exit /b 0

:expect_not
call :fetch %2 %3
findstr /l /c:"!WANT!" "%OUT%" >nul 2>nul
if errorlevel 1 (call :result ok %1) else (call :result FAIL %1)
exit /b 0

:fetch
if defined AUTH (set "HDR=-H "!AUTH!"") else (set "HDR=")
if "%~1"=="POST" (
    curl -s -m 10 -o "%OUT%" -X POST -H "Content-Type: application/json" !HDR! -d "!BODY!" "%~2"
) else (
    curl -s -m 10 -o "%OUT%" !HDR! "%~2"
)
exit /b 0

:result
if "%~1"=="FAIL" set /a FAILED+=1
if "%~1"=="FAIL" echo   FAIL  %~2
if not "%~1"=="FAIL" echo   ok    %~2
exit /b 0
