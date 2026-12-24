<#
.SYNOPSIS
    Starts every installed Harbor service (DESIGN.md section 11).

.DESCRIPTION
    Starts them last stage first (Adjudicator, Validator, Intake, File Ingest), so each stage has its
    consumer running before work arrives. Needs an elevated shell.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Start-All.ps1
#>
[CmdletBinding()]
param([int]$TimeoutSec = 30)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'HarborClaimServices.ps1')

Assert-Admin 'Start-All.ps1'

$services = @(Get-InstalledHarborClaimServices)
if ($services.Count -eq 0) { throw 'No Harbor services are installed; run Install-Services.ps1 first.' }

[array]::Reverse($services)
foreach ($s in $services) {
    if ($s.Status -ne 'Running') { Start-Service -Name $s.Name }
    $s.WaitForStatus('Running', [TimeSpan]::FromSeconds($TimeoutSec))
    Write-Host "$($s.Name) running" -ForegroundColor Green
}
