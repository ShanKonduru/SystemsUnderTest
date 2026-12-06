@echo off
rem Build Harbor Mutual Certificate Desk, a native Win32 app (C++20, no MFC or .NET), with the Visual Studio C++ build
rem tools (found with vswhere). Output: app\bin\CertificateDesk.exe (the app), app\bin\certdesk-cli.exe (console build
rem for --self-test and --locator-map) and app\bin\releases.json (the UI release rules both read).
setlocal
set "HERE=%~dp0"
if defined VCToolsInstallDir goto :tools
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" echo [build] vswhere.exe not found: install the Visual Studio C++ build tools. 1>&2 & exit /b 1
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VS=%%i"
if not defined VS echo [build] The Visual Studio C++ build tools x64 are not installed. 1>&2 & exit /b 1
call "%VS%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
:tools
if not exist "%HERE%bin" mkdir "%HERE%bin"
if not exist "%HERE%obj" mkdir "%HERE%obj"
set "FLAGS=/nologo /std:c++20 /EHsc /W4 /WX /O2 /utf-8 /permissive- /DUNICODE /D_UNICODE /DWIN32_LEAN_AND_MEAN /DNOMINMAX"
set "LIBS=user32.lib gdi32.lib comctl32.lib comdlg32.lib shell32.lib"
set "SRC="%HERE%json.cpp" "%HERE%domain.cpp" "%HERE%releases.cpp" "%HERE%selftest.cpp" "%HERE%main.cpp" "%HERE%ui.cpp""
cl %FLAGS% /Fo"%HERE%obj\\" %SRC% /Fe"%HERE%bin\CertificateDesk.exe" /link /SUBSYSTEM:WINDOWS %LIBS% >"%HERE%obj\build.log" || ( type "%HERE%obj\build.log" & exit /b 1 )
cl %FLAGS% /DCONSOLE /Fo"%HERE%obj\\" %SRC% /Fe"%HERE%bin\certdesk-cli.exe" /link /SUBSYSTEM:CONSOLE %LIBS% >"%HERE%obj\build.log" || ( type "%HERE%obj\build.log" & exit /b 1 )
copy /y "%HERE%releases.json" "%HERE%bin\releases.json" >nul || exit /b 1
echo [build] %HERE%bin\CertificateDesk.exe
echo [build] %HERE%bin\certdesk-cli.exe
