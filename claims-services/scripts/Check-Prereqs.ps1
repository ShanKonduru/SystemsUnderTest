<#
.SYNOPSIS
    Checks the developer-machine prerequisites listed in DESIGN.md section 14.2.

.DESCRIPTION
    Each check reports OK, WARN or FAIL.
      FAIL - required now (build steps 0-9); the script exits with code 1.
      WARN - only needed for a later build step, or optional.
    Safe to run any number of times; it changes nothing.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Check-Prereqs.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$results = New-Object System.Collections.Generic.List[object]

function Add-Result([string]$Name, [string]$Status, [string]$Detail) {
    $results.Add([pscustomobject]@{ Check = $Name; Status = $Status; Detail = $Detail })
}

function Get-VersionFromText([string]$Text) {
    $m = [regex]::Match($Text, '(\d+)\.(\d+)(\.(\d+))?')
    if ($m.Success) { return [version]$m.Value }
    return $null
}

# --- Windows -----------------------------------------------------------------
$os = Get-CimInstance Win32_OperatingSystem
if ([Environment]::Is64BitOperatingSystem) {
    Add-Result 'Windows (64-bit)' 'OK' $os.Caption
} else {
    Add-Result 'Windows (64-bit)' 'FAIL' "$($os.Caption) is not 64-bit"
}

# --- Admin rights (needed to install services / Event Log sources) ----------
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Add-Result 'Elevated shell' 'OK' 'Running as administrator'
} else {
    Add-Result 'Elevated shell' 'WARN' 'Not elevated. Installing services and Event Log sources needs an elevated shell.'
}

# --- MSMQ --------------------------------------------------------------------
$msmq = Get-Service -Name MSMQ -ErrorAction SilentlyContinue
if (-not $msmq) {
    Add-Result 'MSMQ' 'FAIL' 'Not installed. Elevated: Enable-WindowsOptionalFeature -Online -FeatureName MSMQ-Server -All'
} elseif ($msmq.Status -ne 'Running') {
    Add-Result 'MSMQ' 'FAIL' "Installed but $($msmq.Status). Run: Start-Service MSMQ"
} else {
    Add-Result 'MSMQ' 'OK' "Running (start type $($msmq.StartType))"
}

# --- Visual Studio Build Tools (C++) and CMake -------------------------------
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$vsPath = $null
if (Test-Path $vswhere) {
    $vsPath = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
if ($vsPath) {
    $vsVer = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property catalog_productLineVersion
    Add-Result 'VS Build Tools (C++)' 'OK' "Version $vsVer at $vsPath"

    $cmake = Get-Command cmake -ErrorAction SilentlyContinue
    $cmakePath = if ($cmake) { $cmake.Source } else { Join-Path $vsPath 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe' }
    if (Test-Path $cmakePath) {
        $v = Get-VersionFromText ((& $cmakePath --version) | Select-Object -First 1)
        Add-Result 'CMake' 'OK' "$v ($cmakePath)"
    } else {
        Add-Result 'CMake' 'FAIL' 'Not found. Add the "C++ CMake tools for Windows" component to VS Build Tools.'
    }
} else {
    Add-Result 'VS Build Tools (C++)' 'FAIL' 'No installation with the C++ (VC.Tools.x86.x64) workload found'
    Add-Result 'CMake' 'FAIL' 'Comes with VS Build Tools'
}

# --- Python 3.12+ 64-bit -----------------------------------------------------
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) {
    $info = & $py.Source -c "import sys, struct; print('%d.%d.%d' % sys.version_info[:3], struct.calcsize('P') * 8)"
    $parts = $info.Trim().Split(' ')
    $ver = [version]$parts[0]
    if ($ver -ge [version]'3.12' -and $parts[1] -eq '64') {
        Add-Result 'Python 3.12+ (64-bit)' 'OK' "$($parts[0]) $($parts[1])-bit ($($py.Source))"
    } else {
        Add-Result 'Python 3.12+ (64-bit)' 'FAIL' "Found $($parts[0]) $($parts[1])-bit; need 3.12+ 64-bit"
    }
} else {
    Add-Result 'Python 3.12+ (64-bit)' 'FAIL' 'python not on PATH'
}

# --- Node.js (the Angular 20 UI, step 9; needs 20.19+) -----------------------
$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) {
    $v = Get-VersionFromText (& $node.Source --version)
    if ($v -ge [version]'20.19') { Add-Result 'Node.js' 'OK' "v$v" }
    else { Add-Result 'Node.js' 'FAIL' "v$v is too old for Angular 20 (needs 20.19+)" }
} else {
    Add-Result 'Node.js' 'FAIL' 'Not found; the UI (ui) needs Node.js 20.19+ with npm'
}

# --- Angular CLI 20 (optional: ui uses its own copy through npm) ---------
$ng = Get-Command ng -ErrorAction SilentlyContinue
if ($ng) {
    # NG_CLI_ANALYTICS=false: never stop at the analytics question. (ng version has no
    # --skip-confirmation option: passing one makes it print nothing.)
    $ngOut = (& cmd /c "set NG_CLI_ANALYTICS=false&& ng version 2>nul") -join "`n"
    $m = [regex]::Match($ngOut, 'Angular CLI\s*:\s*(\d+)\.')
    if ($m.Success -and [int]$m.Groups[1].Value -ge 20) { Add-Result 'Angular CLI 20' 'OK' "Major version $($m.Groups[1].Value)" }
    else { Add-Result 'Angular CLI 20' 'WARN' 'Installed but version 20+ not detected. Run: npm i -g @angular/cli@20' }
} else {
    Add-Result 'Angular CLI 20' 'WARN' 'Not installed globally (optional: npm run build/test in ui use the local copy)'
}

# --- SQLite CLI (optional) ---------------------------------------------------
$sqlite = Get-Command sqlite3 -ErrorAction SilentlyContinue
if ($sqlite) { Add-Result 'SQLite CLI (optional)' 'OK' $sqlite.Source }
else { Add-Result 'SQLite CLI (optional)' 'WARN' 'Not found; only used to inspect the database by hand' }

# --- Docker in Windows containers mode (step 11) -----------------------------
$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($docker) {
    $serverOs = $null
    try { $serverOs = (& cmd /c "docker version --format {{.Server.Os}} 2>nul") } catch { }
    if ($serverOs -eq 'windows') { Add-Result 'Docker (Windows containers)' 'OK' 'Engine in Windows containers mode' }
    elseif ($serverOs) { Add-Result 'Docker (Windows containers)' 'WARN' "Engine in '$serverOs' mode; switch to Windows containers before step 11" }
    else { Add-Result 'Docker (Windows containers)' 'WARN' 'Docker CLI found but engine not reachable; needed in step 11' }
} else {
    Add-Result 'Docker (Windows containers)' 'WARN' 'Not installed; needed in step 11'
}

# --- Report ------------------------------------------------------------------
foreach ($r in $results) {
    $color = switch ($r.Status) { 'OK' { 'Green' } 'WARN' { 'Yellow' } default { 'Red' } }
    Write-Host ('[{0,-4}] ' -f $r.Status) -ForegroundColor $color -NoNewline
    Write-Host ('{0,-28} {1}' -f $r.Check, $r.Detail)
}

$failed = @($results | Where-Object { $_.Status -eq 'FAIL' }).Count
$warned = @($results | Where-Object { $_.Status -eq 'WARN' }).Count
Write-Host ''
if ($failed -gt 0) {
    Write-Host "$failed required prerequisite(s) missing, $warned warning(s)." -ForegroundColor Red
    exit 1
}
Write-Host "All required prerequisites OK ($warned warning(s) for later steps or optional items)." -ForegroundColor Green
exit 0
