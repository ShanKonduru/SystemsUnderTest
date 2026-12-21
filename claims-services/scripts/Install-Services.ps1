<#
.SYNOPSIS
    Registers the Harbor Windows services and their Event Log sources (DESIGN.md section 11).

.DESCRIPTION
    For each service whose executable has been built:
      - an existing registration is removed first (so a re-run picks up the current path),
      - <exe> --install registers it: automatic start, LocalSystem, depends on MSMQ,
        Event Log source HarborClaims.<Service>, and recovery: the SCM restarts it 5 s after a
        crash or an error exit (then 5 s, then every 30 s; DESIGN.md section 11),
      - with -Account Virtual it then runs as its own virtual account NT SERVICE\<name> instead
        of LocalSystem, with only the rights it uses (see HarborClaimServices.ps1).
    Services that are not built yet are skipped with a warning.

    The services run the executables from -BinDir. Stop them (Stop-All.ps1) before
    rebuilding, or the build cannot replace the files.

    Then one account (by default the one running this script) is allowed to start, stop and
    query these four services without admin rights, so test tools can control them from a
    normal shell. Only these
    services are affected. Reinstalling resets the permissions, which is why it happens here.

    Needs an elevated shell. Safe to re-run.

.PARAMETER BinDir
    Folder with the built executables. Default: services\build\Release\bin.

.PARAMETER Start
    Start the services after registering them (Start-All.ps1).

.PARAMETER GrantControlTo
    The account allowed to start and stop the services without admin rights
    (DOMAIN\user). Default: the account running this script.

.PARAMETER Account
    LocalSystem (default) or Virtual: each service runs as NT SERVICE\<service name> with read
    access to -BinDir, modify on -DataDir, receive on its own input queue and send on its output
    queues only. Re-running without -Account Virtual goes back to LocalSystem (the grants stay).

.PARAMETER DataDir
    The data folder the services use (config.ini, claims.db, logs, edi). Only used with
    -Account Virtual. Default: C:\ProgramData\HarborClaims.

.PARAMETER NoGrant
    Do not grant any account control (only administrators can start and stop them).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Install-Services.ps1 -Start
    powershell -ExecutionPolicy Bypass -File scripts\Install-Services.ps1 -GrantControlTo CONTOSO\tester
    powershell -ExecutionPolicy Bypass -File scripts\Install-Services.ps1 -Account Virtual -Start
#>
[CmdletBinding()]
param(
    [string]$BinDir,
    [switch]$Start,
    [string]$GrantControlTo,
    [switch]$NoGrant,
    [ValidateSet('LocalSystem', 'Virtual')]
    [string]$Account = 'LocalSystem',
    [string]$DataDir = (Join-Path $env:ProgramData 'HarborClaims')
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'HarborClaimServices.ps1')

Assert-Admin 'Install-Services.ps1'
if (-not $BinDir) { $BinDir = $DefaultBinDir }
$BinDir = (Resolve-Path $BinDir).Path
if ($NoGrant -and $GrantControlTo) { throw '-NoGrant and -GrantControlTo cannot be used together.' }
$grantee = if ($GrantControlTo) { $GrantControlTo } else { Get-CurrentAccount }
if (-not $NoGrant) { [void](Resolve-AccountSid $grantee) }   # fail before changing anything

$installed = 0
foreach ($svc in $HarborClaimServices) {
    $exe = Join-Path $BinDir $svc.Exe
    if (-not (Test-Path $exe)) {
        Write-Warning "$($svc.Exe) not built yet; $($svc.Name) skipped"
        continue
    }

    if (Get-Service -Name $svc.Name -ErrorAction SilentlyContinue) {
        & $exe --uninstall | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "$($svc.Exe) --uninstall failed (exit $LASTEXITCODE)" }
        Wait-ServiceGone $svc.Name
    }

    & $exe --install
    if ($LASTEXITCODE -ne 0) { throw "$($svc.Exe) --install failed (exit $LASTEXITCODE)" }
    $runAs = 'LocalSystem'
    if ($Account -eq 'Virtual') {
        if (-not (Test-Path $DataDir)) { throw "$DataDir does not exist (run Setup-Db.ps1 first)" }
        Set-ServiceVirtualAccount $svc.Name
        Grant-VirtualAccountAccess $svc.Name $BinDir $DataDir
        $runAs = Get-VirtualAccount $svc.Name
    }
    Write-Host "Installed $($svc.Name) -> $exe (runs as $runAs)" -ForegroundColor Green
    $installed++
    if (-not $NoGrant) { [void](Grant-ServiceControlTo $svc.Name $grantee) }
}

if ($installed -eq 0) { throw "No service executables found in $BinDir; run Build-Services.ps1 first." }
if (-not $NoGrant) { Write-Host "$grantee can start, stop and query these services without admin rights." -ForegroundColor Green }

if ($Start) { & (Join-Path $PSScriptRoot 'Start-All.ps1') }
