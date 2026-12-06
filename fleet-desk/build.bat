@echo off
rem Build Harbor Mutual Fleet Desk (WPF, .NET 10) with the .NET SDK. Output: fleet-desk\bin\FleetDesk.exe (the app),
rem fleet-desk\bin\fleetdesk-cli.exe (console build for --self-test and --locator-map) and fleet-desk\bin\releases.json.
setlocal
set "HERE=%~dp0"
dotnet build "%HERE%src\FleetDesk.Cli\FleetDesk.Cli.csproj" -c Release -o "%HERE%bin" -nologo -v quiet -clp:ErrorsOnly || exit /b 1
echo [build] %HERE%bin\FleetDesk.exe
echo [build] %HERE%bin\fleetdesk-cli.exe
