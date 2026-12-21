<#
.SYNOPSIS
    Launches the claims monitoring UI (DESIGN.md section 9): the monitoring API serving
    the built Angular app, then opens it in the browser.

.DESCRIPTION
    1. Checks .venv and installs the monitoring API (api) into it if it is missing.
    2. Builds the UI (ui\dist\claimsui\browser) if there is no build yet, or with -Rebuild
       (runs npm ci first when ui\node_modules is missing).
    3. Starts `python -m claimsapi --ui-dir ...` on -Port, waits for /api/health, opens the browser
       and keeps running until you press Ctrl+C (or close the window).

    The UI shows whatever the services and queues are doing; start them with Start-All.ps1
    (elevated) to see claims flow. Without a database the UI still opens and says so.
    No admin rights needed.

.PARAMETER Port
    Port for the API and UI (default 8740).

.PARAMETER Rebuild
    Rebuild the UI even if a build exists (after pulling UI changes).

.PARAMETER NoBrowser
    Do not open the browser.

.PARAMETER Config
    The services' config.ini (default: C:\ProgramData\HarborClaims\config.ini).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Start-UI.ps1
    powershell -ExecutionPolicy Bypass -File scripts\Start-UI.ps1 -Port 8080 -Rebuild
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$Port = 8740,
    [switch]$Rebuild,
    [switch]$NoBrowser,
    [string]$Config
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$venvPy = Join-Path $repo '.venv\Scripts\python.exe'
$uiDir = Join-Path $repo 'ui'
$uiBuild = Join-Path $uiDir 'dist\claimsui\browser'
$url = "http://127.0.0.1:$Port"

function Fail([string]$Message) {
    Write-Host "Start-UI: $Message" -ForegroundColor Red
    exit 1
}

# --- 0. The port must be free (checked first: fail before any install or build) -----------
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    $owner = (Get-Process -Id $busy[0].OwningProcess -ErrorAction SilentlyContinue).ProcessName
    Fail "port $Port is already in use (by $owner, PID $($busy[0].OwningProcess)). Close it or use -Port <other>."
}

# --- 1. Python environment and the API ------------------------------------------------
if (-not (Test-Path $venvPy)) {
    Write-Host 'Creating .venv...'
    & python -m venv (Join-Path $repo '.venv')
    if ($LASTEXITCODE -ne 0) { Fail 'could not create .venv (is Python 3.12 on PATH?)' }
}
& $venvPy -c 'import claimsapi' 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing the monitoring API (api)...'
    & $venvPy -m pip install -q --disable-pip-version-check -e (Join-Path $repo 'api')
    if ($LASTEXITCODE -ne 0) { Fail 'pip install of api failed' }
}

# --- 2. The UI build ---------------------------------------------------------------------
if ($Rebuild -or -not (Test-Path (Join-Path $uiBuild 'index.html'))) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Fail 'npm not found: install Node.js 20.19+ (see Check-Prereqs.ps1)' }
    Push-Location $uiDir
    try {
        $env:NG_CLI_ANALYTICS = 'false'
        if (-not (Test-Path (Join-Path $uiDir 'node_modules'))) {
            Write-Host 'Installing UI dependencies (npm ci)...'
            & npm ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { Fail 'npm ci failed in ui' }
        }
        Write-Host 'Building the UI...'
        & npm run build
        if ($LASTEXITCODE -ne 0) { Fail 'npm run build failed in ui' }
    } finally {
        Pop-Location
    }
}

# --- 3. Start the API with the UI ------------------------------------------------------------
$apiArgs = @('-m', 'claimsapi', '--host', '127.0.0.1', '--port', "$Port", '--ui-dir', $uiBuild)
if ($Config) { $apiArgs += @('--config', $Config) }
$api = Start-Process -FilePath $venvPy -ArgumentList $apiArgs -NoNewWindow -PassThru

try {
    $deadline = (Get-Date).AddSeconds(30)
    $up = $false
    while ((Get-Date) -lt $deadline -and -not $api.HasExited) {
        try {
            $health = Invoke-RestMethod -Uri "$url/api/health" -TimeoutSec 2
            $up = $true
            break
        } catch {
            Start-Sleep -Milliseconds 300
        }
    }
    if (-not $up) { Fail "the API did not answer on $url/api/health (see its output above)" }

    Write-Host ''
    Write-Host "Harbor Mutual Claims Monitor:  $url" -ForegroundColor Green
    Write-Host "API docs:             $url/docs"
    if ($health.database -ne 'ok') {
        Write-Host "Warning: the API has no database ($($health.database)). Run Setup-Db.ps1 (elevated)." -ForegroundColor Yellow
    }
    Write-Host 'Press Ctrl+C to stop.'
    Write-Host ''
    if (-not $NoBrowser) { Start-Process $url }

    $api.WaitForExit()
    if ($api.ExitCode -ne 0) { Fail "the API stopped with exit code $($api.ExitCode)" }
} finally {
    if (-not $api.HasExited) { Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue }
}
