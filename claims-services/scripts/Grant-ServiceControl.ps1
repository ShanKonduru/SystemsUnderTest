<#
.SYNOPSIS
    Lets one account start, stop and query the installed Harbor services without admin rights.

.DESCRIPTION
    Install-Services.ps1 already does this on every install. Use this script for services that
    are installed already, without reinstalling them. Only the four Harbor services are
    affected; nothing else on the machine changes. Needs an elevated shell. Safe to re-run.

.PARAMETER Account
    DOMAIN\user to grant. Default: the account running this script.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Grant-ServiceControl.ps1
#>
[CmdletBinding()]
param([string]$Account)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'HarborClaimServices.ps1')
Assert-Admin 'Grant-ServiceControl.ps1'
if (-not $Account) { $Account = Get-CurrentAccount }
[void](Resolve-AccountSid $Account)

$installed = @(Get-InstalledHarborClaimServices)
if ($installed.Count -eq 0) { throw 'No Harbor services are installed; run Install-Services.ps1.' }
foreach ($svc in $installed) {
    $changed = Grant-ServiceControlTo $svc.Name $Account
    Write-Host ("{0}: {1}" -f $svc.Name, $(if ($changed) { "granted to $Account" } else { "$Account already has control" }))
}
