@echo off
rem Build the PharmacyAssist touch client with the C# compiler that ships with Windows (.NET Framework 4.x); no SDK.
rem Output: client\bin\PharmacyAssist.exe (the touch client), client\bin\pharmacyassist-cli.exe (console build for
rem --self-test and --locator-map) and client\bin\releases.json (the UI release rules both read).
setlocal
set "HERE=%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
    echo [build] .NET Framework 4.x C# compiler not found. 1>&2
    exit /b 1
)
if not exist "%HERE%bin" mkdir "%HERE%bin"
set "REFS=/r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll"
set "SRC="%HERE%Program.cs" "%HERE%Shared.cs" "%HERE%Api.cs" "%HERE%Releases.cs" "%HERE%Forms.cs" "%HERE%SelfTest.cs""
"%CSC%" /nologo /target:winexe /optimize+ /warnaserror+ /out:"%HERE%bin\PharmacyAssist.exe" %REFS% %SRC%
if errorlevel 1 exit /b 1
"%CSC%" /nologo /target:exe /optimize+ /warnaserror+ /define:CONSOLE /out:"%HERE%bin\pharmacyassist-cli.exe" %REFS% %SRC%
if errorlevel 1 exit /b 1
copy /y "%HERE%releases.json" "%HERE%bin\releases.json" >nul
if errorlevel 1 exit /b 1
echo [build] %HERE%bin\PharmacyAssist.exe
echo [build] %HERE%bin\pharmacyassist-cli.exe
