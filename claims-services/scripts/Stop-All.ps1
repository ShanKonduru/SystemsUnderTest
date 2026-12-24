<#
.SYNOPSIS
    Stops every installed Harbor service (DESIGN.md section 11).

.DESCRIPTION
    Stops them front door first (File Ingest, Intake, Validator, Adjudicator), so no stage receives
    new work after it is asked to stop. Each service finishes its current message.
    Needs an elevated shell.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Stop-All.ps1
#>
[CmdletBinding()]
param([int]$TimeoutSec = 30)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'HarborClaimServices.ps1')

Assert-Admin 'Stop-All.ps1'

foreach ($s in @(Get-InstalledHarborClaimServices)) {
    if ($s.Status -ne 'Stopped') { Stop-Service -Name $s.Name }
    $s.WaitForStatus('Stopped', [TimeSpan]::FromSeconds($TimeoutSec))
    Write-Host "$($s.Name) stopped" -ForegroundColor Green
}
