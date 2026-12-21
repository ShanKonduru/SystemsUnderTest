<#
.SYNOPSIS
    Stops and removes the Harbor Windows services and their Event Log sources (DESIGN.md section 11).

.DESCRIPTION
    Uses <exe> --uninstall when the executable is still there, otherwise sc.exe delete.
    Queues, the database and log files are left alone. Needs an elevated shell.
    Safe to re-run: services that are not installed are skipped.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Uninstall-Services.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'HarborClaimServices.ps1')

Assert-Admin 'Uninstall-Services.ps1'

foreach ($svc in $HarborClaimServices) {
    $cim = Get-CimInstance Win32_Service -Filter "Name = '$($svc.Name)'"
    if (-not $cim) {
        Write-Host "$($svc.Name) is not installed"
        continue
    }

    $exe = $cim.PathName.Trim('"')
    if (Test-Path $exe) {
        & $exe --uninstall
        if ($LASTEXITCODE -ne 0) { throw "$($svc.Exe) --uninstall failed (exit $LASTEXITCODE)" }
    } else {
        Write-Warning "$exe is gone; removing $($svc.Name) with sc.exe (Event Log source left in place)"
        Stop-Service -Name $svc.Name -Force -ErrorAction SilentlyContinue
        & sc.exe delete $svc.Name | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "sc.exe delete $($svc.Name) failed (exit $LASTEXITCODE)" }
    }
    Wait-ServiceGone $svc.Name
    Write-Host "Removed $($svc.Name)" -ForegroundColor Green
}
