@echo off
rem Harbor Mutual Claims Workbench: install the packages once (npm ci), then launch. Options go to the app:
rem   start_claims_workbench.bat --reset --release v3 --drift 10      (see --help)
setlocal
cd /d "%~dp0"
if not exist node_modules\electron\dist\electron.exe (
  call npm ci || exit /b 1
)
node_modules\electron\dist\electron.exe . %*
