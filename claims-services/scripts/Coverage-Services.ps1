<#
.SYNOPSIS
    Line coverage of the C++ services, with thresholds (white-box test readiness).

.DESCRIPTION
    Uses Microsoft.CodeCoverage.Console, which ships with Visual Studio Build Tools (no extra
    install), on a separate coverage build (Build-Services.ps1 -Coverage: Debug, linked with
    /PROFILE, in services\build\Coverage, never the folder the installed services run from).

      1. The unit tests (hccommon_tests.exe) under the collector.
      2. The MSMQ integration tests (hccommon_msmq_tests.exe), if the MSMQ service runs.
      3. With -Ecosystem: copies of the four service executables are instrumented, a collector
         runs in server mode, and the white-box process tests (tests\integration:
         test_ecosystem.py, test_service_exes.py, test_file_ingest_exe.py) run against those
         copies (HC_BIN_DIR), so main.cpp, the service host and every path a real process takes
         are measured too.

    coverage_report.py merges the Cobertura files, keeps the service sources and checks them
    against services\coverage-thresholds.json (key paths, core, process level). The
    collector measures lines only; it reports no branch data for native code.

    Output: test-output\coverage\cpp (summary.md, summary.json, the Cobertura files).
    Exit code 1 when a threshold is missed (unless -NoThreshold).

.PARAMETER Ecosystem
    Also measure the multi-process white-box tests (needs MSMQ and the API package installed
    in .venv for the message encoder; about a minute).

.PARAMETER NoBuild
    Use the existing coverage build.

.PARAMETER Out
    Output folder. Default: test-output\coverage\cpp.

.PARAMETER NoThreshold
    Report only; always exit 0 when the measurement worked.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Coverage-Services.ps1
    powershell -ExecutionPolicy Bypass -File scripts\Coverage-Services.ps1 -Ecosystem
#>
[CmdletBinding()]
param(
    [switch]$Ecosystem,
    [switch]$NoBuild,
    [string]$Out,
    [switch]$NoThreshold
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$services = Join-Path $repo 'services'
$build = Join-Path $services 'build\Coverage'
$bin = Join-Path $build 'bin'
$venvPy = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) { $venvPy = 'python' }   # CI: no .venv, the runner's Python
if (-not $Out) { $Out = Join-Path $repo 'test-output\coverage\cpp' }
$Out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
$env:DOTNET_COVERAGE_NOLOGO = '1'

function Find-Collector {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (Test-Path $vswhere) {
        foreach ($vs in @(& $vswhere -all -products * -property installationPath)) {
            $exe = Join-Path $vs 'Common7\IDE\Extensions\Microsoft\CodeCoverage.Console\Microsoft.CodeCoverage.Console.exe'
            if (Test-Path $exe) { return $exe }
        }
    }
    throw 'Microsoft.CodeCoverage.Console.exe not found (it ships with Visual Studio Build Tools 17.3 or later).'
}

function Test-MsmqRunning {
    $s = Get-Service MSMQ -ErrorAction SilentlyContinue
    return $s -and $s.Status -eq 'Running'
}

$collector = Find-Collector
Write-Host "Collector: $collector"
if (-not $NoBuild) {
    & (Join-Path $PSScriptRoot 'Build-Services.ps1') -Config Debug -Coverage
}
if (-not (Test-Path (Join-Path $bin 'hccommon_tests.exe'))) { throw "No coverage build in $build (run without -NoBuild)." }

if (Test-Path $Out) { Remove-Item $Out -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$reports = New-Object System.Collections.Generic.List[string]
$skipGroups = @()
$failures = New-Object System.Collections.Generic.List[string]

function Invoke-Collected([string]$Name, [string]$Exe) {
    $report = Join-Path $Out "$Name.cobertura.xml"
    Write-Host "== $Name ==" -ForegroundColor Cyan
    & $collector collect --output $report --output-format cobertura $Exe --gtest_brief=1
    if ($LASTEXITCODE -ne 0) { $failures.Add($Name) }
    if (Test-Path $report) { $reports.Add($report) }
}

Invoke-Collected 'unit' (Join-Path $bin 'hccommon_tests.exe')
if (Test-MsmqRunning) {
    Invoke-Collected 'msmq' (Join-Path $bin 'hccommon_msmq_tests.exe')
} else {
    Write-Warning 'MSMQ is not running: the MSMQ integration tests are not measured (group msmq not gated).'
    $skipGroups += @('--skip-group', 'msmq')
}

if ($Ecosystem) {
    if (-not (Test-MsmqRunning)) { throw '-Ecosystem needs the MSMQ service.' }
    Write-Host '== ecosystem (instrumented service executables) ==' -ForegroundColor Cyan
    # Instrument copies, so the coverage build itself stays as linked (instrumenting twice fails).
    $instrumented = Join-Path $Out 'bin'
    New-Item -ItemType Directory -Force -Path $instrumented | Out-Null
    Copy-Item (Join-Path $bin '*.exe'), (Join-Path $bin '*.pdb') $instrumented
    $session = 'hccov-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
    foreach ($exe in 'ClaimFileIngestSvc.exe', 'ClaimIntakeSvc.exe', 'ClaimValidatorSvc.exe', 'ClaimAdjudicatorSvc.exe') {
        & $collector instrument (Join-Path $instrumented $exe) --session-id $session | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "instrumenting $exe failed (exit $LASTEXITCODE)" }
    }
    $report = Join-Path $Out 'ecosystem.cobertura.xml'
    $server = Start-Process $collector -PassThru -WindowStyle Hidden -ArgumentList @(
        'collect', '--session-id', $session, '--server-mode', '--output', $report, '--output-format', 'cobertura')
    Start-Sleep -Seconds 3
    $env:HC_BIN_DIR = $instrumented
    try {
        Push-Location $repo
        & $venvPy -m pytest -q -p no:cacheprovider `
            'tests\integration\test_ecosystem.py' 'tests\integration\test_service_exes.py' `
            'tests\integration\test_file_ingest_exe.py' "--basetemp=$(Join-Path $Out 'pytest')"
        if ($LASTEXITCODE -ne 0) { $failures.Add('ecosystem tests') }
    } finally {
        Pop-Location
        Remove-Item Env:\HC_BIN_DIR
        & $collector shutdown $session | Out-Null
        if (-not $server.WaitForExit(120000)) { $server.Kill(); $failures.Add('ecosystem collector did not finish') }
    }
    if (Test-Path $report) { $reports.Add($report) } else { $failures.Add('no ecosystem coverage report') }
}

Write-Host '== Summary ==' -ForegroundColor Cyan
$thresholds = Join-Path $services 'coverage-thresholds.json'
& $venvPy (Join-Path $PSScriptRoot 'coverage_report.py') --root $services --thresholds $thresholds --out $Out @skipGroups @reports
$reportCode = $LASTEXITCODE
Write-Host "Report: $(Join-Path $Out 'summary.md')"

if ($failures.Count -gt 0) {
    Write-Host "FAILED: $($failures -join ', ')" -ForegroundColor Red
    exit 1
}
if ($reportCode -eq 1 -and -not $NoThreshold) { exit 1 }
if ($reportCode -gt 1) { exit $reportCode }
exit 0
