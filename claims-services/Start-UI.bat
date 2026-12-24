@echo off
rem Launches the monitoring API and UI: double-click, or run from cmd.
rem Options pass through, e.g.  Start-UI.bat -Port 8080 -Rebuild -NoBrowser
rem See scripts\Start-UI.ps1 for details.
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Start-UI.ps1" %*
set rc=%errorlevel%
rem Keep the window open on failure (double-click), but return the real exit code.
if not "%rc%"=="0" pause
exit /b %rc%