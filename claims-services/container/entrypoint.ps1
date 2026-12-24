<#
.SYNOPSIS
    Startup of the Harbor "appliance" container (DESIGN.md section 15.4).

.DESCRIPTION
    1. Start MSMQ and wait until it runs.
    2. Create the five queues (Setup-Msmq.ps1 -GrantRemote: safe to re-run; test tools on the
       host reach them over DIRECT=TCP).
    3. Create the database, but only when claims.db does not exist yet: it lives on the
       volume (C:\ProgramData\HarborClaims) and survives the container being re-created.
    4. Register the four services from C:\Harbor\bin (Install-Services.ps1) and start them,
       last stage first, File Ingest last (Start-All.ps1).
    5. Run the monitoring API on 0.0.0.0:8000; it also serves the UI (CLAIMSAPI_UI_DIR).
    6. Supervise: copy new service log lines to stdout (docker logs) and exit only when the
       API process ends. A stopped Windows service does NOT end the container: resilience
       tests stop services on purpose.
    On 'docker stop' the services are stopped front door first (Stop-All.ps1), so each one
    finishes its current message; give it time with stop_grace_period (docker-compose.yml).
#>
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$home_ = if ($env:HARBOR_HOME) { $env:HARBOR_HOME } else { 'C:\Harbor' }
$scripts = Join-Path $home_ 'scripts'
$dataDir = Join-Path $env:ProgramData 'HarborClaims'
$logDir = Join-Path $dataDir 'logs'
$python = Join-Path $env:HC_PYTHON_HOME 'python.exe'

# The setup scripts call 'python' (Setup-Db.ps1 uses its sqlite3 module).
$env:PATH = "$($env:HC_PYTHON_HOME);$(Join-Path $env:HC_PYTHON_HOME 'Scripts');$($env:PATH)"

function Step([string]$Text) { Write-Host "[entrypoint] $Text" }

# --- 1. MSMQ ----------------------------------------------------------------------------------
Step 'starting MSMQ'
Start-Service MSMQ
(Get-Service MSMQ).WaitForStatus('Running', [TimeSpan]::FromSeconds(60))

# --- 2. Queues --------------------------------------------------------------------------------
Step 'creating the queues'
& (Join-Path $scripts 'Setup-Msmq.ps1') -GrantRemote

# --- 3. Database (first start only) -------------------------------------------------------------
if (Test-Path (Join-Path $dataDir 'claims.db')) {
    Step "keeping the existing database in $dataDir"
} else {
    Step "creating the database in $dataDir"
    & (Join-Path $scripts 'Setup-Db.ps1') -DataDir $dataDir
}

# --- 4. Services ----------------------------------------------------------------------------------
Step 'installing and starting the services'
& (Join-Path $scripts 'Install-Services.ps1') -BinDir (Join-Path $home_ 'bin')
& (Join-Path $scripts 'Start-All.ps1')

# --- 5. API + UI ------------------------------------------------------------------------------------
$env:CLAIMSAPI_HOST = '0.0.0.0'
if (-not $env:CLAIMSAPI_PORT) { $env:CLAIMSAPI_PORT = '8000' }
$env:CLAIMSAPI_CONFIG = Join-Path $dataDir 'config.ini'
$env:CLAIMSAPI_UI_DIR = Join-Path $home_ 'ui'
Step "starting the API and UI on port $($env:CLAIMSAPI_PORT)"
$api = Start-Process -FilePath $python -ArgumentList '-m', 'claimsapi' -NoNewWindow -PassThru

# --- 6. Supervise -------------------------------------------------------------------------------------
$positions = @{}
function Write-NewLogLines {
    if (-not (Test-Path $logDir)) { return }
    foreach ($f in Get-ChildItem $logDir -Filter *.log -File) {
        $pos = if ($positions.ContainsKey($f.FullName)) { $positions[$f.FullName] } else { 0L }
        if ($f.Length -lt $pos) { $pos = 0L }   # the log rolled over
        if ($f.Length -eq $pos) { continue }
        $stream = [IO.File]::Open($f.FullName, 'Open', 'Read', 'ReadWrite, Delete')
        try {
            [void]$stream.Seek($pos, 'Begin')
            $reader = New-Object IO.StreamReader($stream)
            while ($null -ne ($line = $reader.ReadLine())) { Write-Host "[$($f.BaseName)] $line" }
            $positions[$f.FullName] = $stream.Position
        } finally {
            $stream.Dispose()
        }
    }
}

try {
    Step 'ready'
    while (-not $api.HasExited) {
        Write-NewLogLines
        Start-Sleep -Seconds 1
    }
    Step "the API process ended (exit $($api.ExitCode)); stopping the container"
    exit $api.ExitCode
} finally {
    Step 'stopping the services'
    try { & (Join-Path $scripts 'Stop-All.ps1') } catch { Write-Host "[entrypoint] Stop-All: $_" }
}
