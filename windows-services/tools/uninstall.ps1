<#
.SYNOPSIS
  Stops and removes a Harbor Mutual Windows service (run as Administrator).
.EXAMPLE
  tools\uninstall.ps1 -Name HarborDocumentIntake
#>
param([Parameter(Mandatory)][string]$Name)
$ErrorActionPreference = 'Stop'
$svc = Get-Service -Name $Name -ErrorAction SilentlyContinue
if (-not $svc) { Write-Output "$Name is not installed"; return }
if ($svc.Status -ne 'Stopped') { Stop-Service -Name $Name -Force; $svc.WaitForStatus('Stopped', '00:00:30') }
sc.exe delete $Name | Out-Null
Write-Output "Removed $Name"
