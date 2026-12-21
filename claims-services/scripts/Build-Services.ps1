<#
.SYNOPSIS
    Builds the C++ services (services) with CMake + Ninja + MSVC, and optionally runs ctest.

.DESCRIPTION
    Works from any PowerShell: it finds Visual Studio Build Tools with vswhere and
    loads the x64 developer environment (vcvars64.bat) into this process first.

    Output: services\build\<Config>\  (hcqtool.exe, hc_host_probe.exe, test executables)

.PARAMETER Config
    Release (default) or Debug.

.PARAMETER Test
    Run ctest after building. Use -Label to pick a subset.

.PARAMETER Label
    ctest label filter used with -Test: 'unit', 'msmq', or '' for all tests.

.PARAMETER JUnit
    With -Test: also write the ctest results as JUnit XML to this file (for the Allure report).

.PARAMETER NoTests
    Do not build the GoogleTest executables (HC_BUILD_TESTS=OFF).

.PARAMETER Clean
    Delete the build folder first.

.PARAMETER Coverage
    Link with /PROFILE (CMake option HC_COVERAGE) so Coverage-Services.ps1 can instrument the
    executables. Default build folder: services\build\Coverage (never the one the installed
    services run from).

.PARAMETER BuildDir
    Build into this folder instead of services\build\<Config> (Build-Dist.ps1 uses
    services\build\Dist, so it never touches the executables the installed services run).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Build-Services.ps1 -Test
    powershell -ExecutionPolicy Bypass -File scripts\Build-Services.ps1 -Test -Label unit
#>
[CmdletBinding()]
param(
    [ValidateSet('Release', 'Debug')]
    [string]$Config = 'Release',
    [switch]$Test,
    [string]$Label = '',
    [string]$JUnit = '',
    [switch]$NoTests,
    [switch]$Clean,
    [string]$BuildDir = '',
    [switch]$Coverage
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$src = Join-Path $repo 'services'
$build = if ($BuildDir) { $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDir) }
         elseif ($Coverage) { Join-Path $src 'build\Coverage' }
         else { Join-Path $src "build\$Config" }

# --- Developer environment ------------------------------------------------------
if (-not (Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (-not (Test-Path $vswhere)) { throw 'vswhere.exe not found; install Visual Studio Build Tools.' }
    $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vs) { throw 'No Visual Studio installation with the C++ x64 tools was found.' }
    $vcvars = Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
    Write-Host "Loading MSVC environment from $vcvars"
    $envDump = & cmd.exe /c "`"$vcvars`" >nul 2>&1 && set"
    if ($LASTEXITCODE -ne 0) { throw "vcvars64.bat failed (exit $LASTEXITCODE)" }
    foreach ($line in $envDump) {
        $i = $line.IndexOf('=')
        if ($i -gt 0) { [Environment]::SetEnvironmentVariable($line.Substring(0, $i), $line.Substring($i + 1), 'Process') }
    }
}
foreach ($tool in 'cl.exe', 'cmake.exe', 'ninja.exe') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "$tool is not on PATH after loading the MSVC environment." }
}

# --- Configure, build, test -----------------------------------------------------------
if ($Clean -and (Test-Path $build)) {
    Remove-Item $build -Recurse -Force
    Write-Host "Removed $build"
}

$buildTests = if ($NoTests) { 'OFF' } else { 'ON' }
$coverageFlag = if ($Coverage) { 'ON' } else { 'OFF' }
& cmake.exe -S $src -B $build -G Ninja "-DCMAKE_BUILD_TYPE=$Config" "-DIM_BUILD_TESTS=$buildTests" "-DIM_COVERAGE=$coverageFlag"
if ($LASTEXITCODE -ne 0) { throw "CMake configure failed (exit $LASTEXITCODE)" }

& cmake.exe --build $build
if ($LASTEXITCODE -ne 0) {
    # Installed services run straight from build\<Config>\bin, and Windows cannot replace a
    # running .exe (LNK1104). Say so instead of leaving only the linker error.
    $bin = (Join-Path $build 'bin').TrimEnd('\') + '\'
    $running = @(Get-CimInstance Win32_Service -ErrorAction SilentlyContinue |
        Where-Object { $_.State -ne 'Stopped' -and $_.PathName -and $_.PathName.Trim('"').StartsWith($bin, [StringComparison]::OrdinalIgnoreCase) })
    if ($running.Count -gt 0) {
        throw ("Build failed: these services are running from $bin, so their .exe files cannot be replaced: " +
               (($running | ForEach-Object Name) -join ', ') +
               ". Stop them first (elevated: scripts\Stop-All.ps1), then build again.")
    }
    throw "Build failed (exit $LASTEXITCODE)"
}
Write-Host "Build OK: $build" -ForegroundColor Green

if ($Test) {
    if ($NoTests) { throw '-Test cannot be combined with -NoTests' }
    $ctestArgs = @('--test-dir', $build, '--output-on-failure', '--timeout', '60')
    if ($Label) { $ctestArgs += @('-L', $Label) }
    if ($JUnit) {
        # Resolved against the PowerShell location ([IO.Path]::GetFullPath would use the process's).
        $junitPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($JUnit)
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $junitPath) | Out-Null
        $ctestArgs += @('--output-junit', $junitPath)
    }
    & ctest.exe @ctestArgs
    if ($LASTEXITCODE -ne 0) { throw "ctest failed (exit $LASTEXITCODE)" }
}
