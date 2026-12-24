<#
.SYNOPSIS
    Builds the self-contained payload for the Windows container image (DESIGN.md section 15.3).

.DESCRIPTION
    Everything the image needs is built on the host and collected in <repo>\dist\, so the
    image needs no compiler and no Node.js:

      dist\services\   the four service executables and the tools (hcqtool, hc_host_probe),
                       Release, static C runtime (/MT, set in services\CMakeLists.txt), no tests.
                       Built in services\build\Dist: the installed services run from
                       build\Release\bin, which this script never touches.
      dist\ui\         the production Angular build (index.html at the top), built into a
                       separate output folder, so a UI running from ui\dist keeps running.
      dist\api\        the monitoring API package (pip-installable), without tests and caches
      dist\db\         schema.sql and seed.sql
      dist\scripts\    the setup and service scripts (Setup-Msmq, Setup-Db, Install-Services, ...)
      dist\config\     the config.ini template
      dist\build-info.json   git commit, time and what was built

    No admin rights needed. Docker is not needed either: the image is built from dist\ by
    'docker compose build' (docker-compose.yml at the repository root).

.PARAMETER SkipCpp
    Keep dist\services from the last run (do not build the C++ services).

.PARAMETER SkipUi
    Keep dist\ui from the last run (do not build the Angular UI).

.PARAMETER Clean
    Delete services\build\Dist before building (a full C++ rebuild).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Build-Dist.ps1
    powershell -ExecutionPolicy Bypass -File scripts\Build-Dist.ps1 -SkipUi
#>
[CmdletBinding()]
param(
    [switch]$SkipCpp,
    [switch]$SkipUi,
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$aut = $repo
$dist = Join-Path $repo 'dist'
$cppBuild = Join-Path $aut 'services\build\Dist'
$serviceExes = @('ClaimFileIngestSvc.exe', 'ClaimIntakeSvc.exe', 'ClaimValidatorSvc.exe', 'ClaimAdjudicatorSvc.exe')

function Reset-Folder([string]$Path) {
    if (Test-Path $Path) { Remove-Item $Path -Recurse -Force }
    New-Item -ItemType Directory -Path $Path | Out-Null
}

function Copy-Tree([string]$From, [string]$To, [string[]]$ExcludeDirs = @(), [string[]]$ExcludeFiles = @()) {
    # robocopy copies the tree minus the excluded folders/files; exit codes below 8 mean success.
    $rc = @($From, $To, '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/NP')
    if ($ExcludeDirs.Count) { $rc += '/XD'; $rc += $ExcludeDirs }
    if ($ExcludeFiles.Count) { $rc += '/XF'; $rc += $ExcludeFiles }
    & robocopy.exe @rc | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy $From -> $To failed (exit $LASTEXITCODE)" }
    $global:LASTEXITCODE = 0
}

New-Item -ItemType Directory -Force -Path $dist | Out-Null
$built = @()

# --- C++ services (Release, /MT, no tests) ------------------------------------------------
if (-not $SkipCpp) {
    Write-Host '== C++ services (Release, static runtime) ==' -ForegroundColor Cyan
    $buildArgs = @{ Config = 'Release'; NoTests = $true; BuildDir = $cppBuild }
    if ($Clean) { $buildArgs['Clean'] = $true }
    & (Join-Path $PSScriptRoot 'Build-Services.ps1') @buildArgs
    $bin = Join-Path $cppBuild 'bin'
    $target = Join-Path $dist 'services'
    Reset-Folder $target
    Get-ChildItem $bin -Filter *.exe | Copy-Item -Destination $target
    $built += 'services'
}

# --- Angular UI (production build into its own output folder) -------------------------------
if (-not $SkipUi) {
    Write-Host '== Angular UI (production build) ==' -ForegroundColor Cyan
    $ui = Join-Path $aut 'ui'
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { throw 'npm is not on PATH; install Node.js (DESIGN.md section 14.2).' }
    $staging = Join-Path $dist '.ui-build'
    if (Test-Path $staging) { Remove-Item $staging -Recurse -Force }
    Push-Location $ui
    try {
        if (-not (Test-Path (Join-Path $ui 'node_modules'))) {
            & npm.cmd ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw "npm ci failed in $ui (exit $LASTEXITCODE)" }
        }
        & npm.cmd run build -- "--output-path=$staging"
        if ($LASTEXITCODE -ne 0) { throw "ng build failed (exit $LASTEXITCODE)" }
    } finally {
        Pop-Location
    }
    $browser = Join-Path $staging 'browser'
    if (-not (Test-Path (Join-Path $browser 'index.html'))) { throw "The UI build has no $browser\index.html" }
    $target = Join-Path $dist 'ui'
    Reset-Folder $target
    Copy-Tree $browser $target
    Remove-Item $staging -Recurse -Force
    $built += 'ui'
}

# --- API, database scripts, setup scripts, config template -----------------------------------
Write-Host '== API, database, scripts, config ==' -ForegroundColor Cyan
foreach ($part in 'api', 'db', 'scripts', 'config') {
    $target = Join-Path $dist $part
    Reset-Folder $target
}
# Only what pip needs (pyproject.toml + the claimsapi package): api also holds tests, caches and
# leftovers of earlier editable installs that must not end up in the image.
Copy-Item (Join-Path $aut 'api\pyproject.toml') (Join-Path $dist 'api')
Copy-Tree (Join-Path $aut 'api\claimsapi') (Join-Path $dist 'api\claimsapi') -ExcludeDirs @('__pycache__') -ExcludeFiles @('*.pyc')
Copy-Item (Join-Path $aut 'db\*.sql') (Join-Path $dist 'db')
Copy-Item (Join-Path $aut 'scripts\*.ps1') (Join-Path $dist 'scripts')
Copy-Item (Join-Path $aut 'config\config.ini') (Join-Path $dist 'config')
$built += 'api', 'db', 'scripts', 'config'

# --- Check the payload --------------------------------------------------------------------------
$required = @($serviceExes | ForEach-Object { "services\$_" }) + @(
    'ui\index.html', 'api\pyproject.toml', 'api\claimsapi\__main__.py', 'db\schema.sql', 'db\seed.sql',
    'scripts\Setup-Msmq.ps1', 'scripts\Setup-Db.ps1', 'scripts\Install-Services.ps1', 'scripts\Start-All.ps1',
    'scripts\Stop-All.ps1', 'scripts\HarborClaimServices.ps1', 'config\config.ini')
$missing = @($required | Where-Object { -not (Test-Path (Join-Path $dist $_)) })
if ($missing.Count) {
    throw ("dist is incomplete (run without -SkipCpp / -SkipUi at least once): missing " + ($missing -join ', '))
}

$commit = (& git -C $repo rev-parse --short HEAD 2>$null)
$global:LASTEXITCODE = 0
$info = [ordered]@{
    built_utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    commit    = $commit
    rebuilt   = $built
}
$info | ConvertTo-Json | Set-Content -Path (Join-Path $dist 'build-info.json') -Encoding ASCII

Write-Host "dist ready: $dist ($($built -join ', '))" -ForegroundColor Green
