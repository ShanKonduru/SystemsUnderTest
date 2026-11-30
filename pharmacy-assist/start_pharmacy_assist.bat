@echo off
rem Start PharmacyAssist: the twin and the server (in Docker by default), then the touch client on this desktop.
rem
rem   start_pharmacy_assist.bat                       containers up (docker compose), build and launch the client
rem   start_pharmacy_assist.bat --local               the twin and the server from .venv instead of Docker
rem   start_pharmacy_assist.bat --no-docker           only the client: the server is already running
rem   start_pharmacy_assist.bat --release v3 --drift 10   UI release v3, every control renamed every 10 s
rem
rem Every other option goes to the client (--no-build skips the two-second build). The twin's simulator, where you
rem press a finger, tap a badge or scan a package, is http://127.0.0.1:8610. Password for every user: "harbor".
setlocal
set "HERE=%~dp0"
set "MODE=docker"
set "BUILD=1"
set "ARGS="

:args
if "%~1"=="" goto :start
if /I "%~1"=="--local" (set "MODE=local") else if /I "%~1"=="--no-docker" (set "MODE=none") else if /I "%~1"=="--no-build" (set "BUILD=0") else (set ARGS=%ARGS% %1)
shift
goto :args

:start
if "%MODE%"=="docker" (
    docker compose -f "%HERE%docker-compose.yml" up -d --build --wait
    if errorlevel 1 exit /b 1
)
if "%MODE%"=="local" (
    if not exist "%HERE%.venv\Scripts\python.exe" (
        echo [start] %HERE%.venv is missing: see the README to set it up. 1>&2
        exit /b 1
    )
    start "PharmacyAssist twin" /min /d "%HERE%" "%HERE%.venv\Scripts\python.exe" -m pharmacy_assist twin
    start "PharmacyAssist server" /min /d "%HERE%" "%HERE%.venv\Scripts\python.exe" -m pharmacy_assist server
)
if "%BUILD%"=="1" (
    call "%HERE%client\build.bat"
    if errorlevel 1 exit /b 1
)
start "" "%HERE%client\bin\PharmacyAssist.exe" %ARGS%
echo [start] PharmacyAssist launched. Simulator: http://127.0.0.1:8610  Sign in with a finger, a badge, or a user name and "harbor".
