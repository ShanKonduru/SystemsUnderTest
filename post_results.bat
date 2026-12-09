@echo off
rem Post junit.xml and a build to the V&V workbench. Settings come from the environment
rem (VV_API, VV_PRODUCT_ID, VV_TOKEN, VV_ELEMENT_ID, VV_PROTOCOL_ID, VV_PROTOCOL_VERSION, VERSION);
rem see tools\post_results.py. Example:
rem   post_results.bat --artifact dist\refox-sigproc-fw-SE-02-1.0.0.bin --junit junit.xml [--dry-run]
setlocal
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0tools\post_results.py" %*
exit /b %ERRORLEVEL%
