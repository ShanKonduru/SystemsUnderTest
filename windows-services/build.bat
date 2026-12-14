@echo off
rem Build the Harbor Mutual Windows services. Output: windows-services\bin\<Service>\Harbor<Service>.exe
rem   .NET 8:  DocumentIntake, PremiumScheduler
rem   .NET 10: NotificationRelay, ServiceMonitor
rem Needs the .NET 10 SDK (it builds the net8.0 projects too) and, to run them, the .NET 8 and 10 runtimes.
setlocal
set "HERE=%~dp0"
set "DOTNET=dotnet"
where dotnet >nul 2>nul || set "DOTNET=%USERPROFILE%\.dotnet\dotnet.exe"
for %%s in (DocumentIntake PremiumScheduler NotificationRelay ServiceMonitor) do (
  "%DOTNET%" build "%HERE%src\%%s\%%s.csproj" -c Release -o "%HERE%bin\%%s" -nologo -v quiet -clp:ErrorsOnly || exit /b 1
  echo [build] %HERE%bin\%%s
)
