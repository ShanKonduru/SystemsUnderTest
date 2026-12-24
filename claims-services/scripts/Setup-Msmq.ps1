<#
.SYNOPSIS
    Creates the five private transactional MSMQ queues (DESIGN.md section 3).

.DESCRIPTION
    - If MSMQ is not installed, enables the MSMQ-Server feature (needs an elevated shell).
    - Creates any missing queue as a private, transactional queue.
    - Grants full control to SYSTEM (the services run as LocalSystem), the local
      Administrators group and the current user (test tools and the API).
    - Fails if a queue with one of these names exists but is NOT transactional.
      Use -Recreate to delete and re-create all five queues (their messages are lost).

    Safe to re-run: existing queues are left as they are.

.PARAMETER Recreate
    Delete and re-create all five queues.

.PARAMETER Purge
    Remove all messages from all five queues (keeps the queues).

.PARAMETER GrantRemote
    Also let Everyone and ANONYMOUS LOGON send, peek and receive (the Windows container,
    DESIGN.md section 15.4): test tools on the host reach the queues over DIRECT=TCP,
    and MSMQ in workgroup mode sees remote senders as anonymous. Not for a shared machine.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Setup-Msmq.ps1
    powershell -ExecutionPolicy Bypass -File scripts\Setup-Msmq.ps1 -Purge
#>
[CmdletBinding()]
param(
    [switch]$Recreate,
    [switch]$Purge,
    [switch]$GrantRemote
)

$ErrorActionPreference = 'Stop'

$queueNames = @('harbor.claims.intake', 'harbor.claims.validate', 'harbor.claims.adjudicate', 'harbor.claims.result', 'harbor.claims.error')

function Test-IsAdmin {
    $p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# --- MSMQ feature ------------------------------------------------------------
$svc = Get-Service -Name MSMQ -ErrorAction SilentlyContinue
if (-not $svc) {
    if (-not (Test-IsAdmin)) {
        throw 'MSMQ is not installed. Re-run this script from an elevated PowerShell to install it.'
    }
    Write-Host 'Enabling the MSMQ-Server feature...'
    Enable-WindowsOptionalFeature -Online -FeatureName MSMQ-Server -All -NoRestart | Out-Null
    $svc = Get-Service -Name MSMQ
}
if ($svc.Status -ne 'Running') {
    Write-Host 'Starting the MSMQ service...'
    Start-Service MSMQ
}

Add-Type -AssemblyName System.Messaging

# --- Accounts that get full control ------------------------------------------
# Resolved from well-known SIDs so this works on non-English Windows too.
function Get-AccountName([Security.Principal.SecurityIdentifier]$Sid) {
    return $Sid.Translate([Security.Principal.NTAccount]).Value
}
$systemAcct = Get-AccountName (New-Object Security.Principal.SecurityIdentifier([Security.Principal.WellKnownSidType]::LocalSystemSid, $null))
$adminsAcct = Get-AccountName (New-Object Security.Principal.SecurityIdentifier([Security.Principal.WellKnownSidType]::BuiltinAdministratorsSid, $null))
$currentAcct = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$fullControlFor = @($systemAcct, $adminsAcct, $currentAcct) | Select-Object -Unique
$remoteAccts = @()
if ($GrantRemote) {
    $remoteAccts = @(
        Get-AccountName (New-Object Security.Principal.SecurityIdentifier([Security.Principal.WellKnownSidType]::WorldSid, $null))
        Get-AccountName (New-Object Security.Principal.SecurityIdentifier([Security.Principal.WellKnownSidType]::AnonymousSid, $null))
    )
}
$remoteRights = [System.Messaging.MessageQueueAccessRights]::WriteMessage -bor
                [System.Messaging.MessageQueueAccessRights]::PeekMessage -bor
                [System.Messaging.MessageQueueAccessRights]::ReceiveMessage -bor
                [System.Messaging.MessageQueueAccessRights]::GetQueueProperties

# --- Queues ------------------------------------------------------------------
foreach ($name in $queueNames) {
    $path = ".\private$\$name"

    if ($Recreate -and [System.Messaging.MessageQueue]::Exists($path)) {
        [System.Messaging.MessageQueue]::Delete($path)
        Write-Host "Deleted   $path"
    }

    if ([System.Messaging.MessageQueue]::Exists($path)) {
        $q = New-Object System.Messaging.MessageQueue($path)
        if (-not $q.Transactional) {
            throw "Queue $path exists but is not transactional. Re-run with -Recreate (this deletes its messages)."
        }
        Write-Host "Exists    $path"
    } else {
        $q = [System.Messaging.MessageQueue]::Create($path, $true)
        $q.Label = $name
        Write-Host "Created   $path (transactional)"
    }

    foreach ($acct in $fullControlFor) {
        $q.SetPermissions($acct, [System.Messaging.MessageQueueAccessRights]::FullControl, [System.Messaging.AccessControlEntryType]::Allow)
    }
    foreach ($acct in $remoteAccts) {
        $q.SetPermissions($acct, $remoteRights, [System.Messaging.AccessControlEntryType]::Allow)
    }

    if ($Purge) {
        $q.Purge()
        Write-Host "Purged    $path"
    }
    $q.Close()
}

# --- Verify ------------------------------------------------------------------
$existing = [System.Messaging.MessageQueue]::GetPrivateQueuesByMachine('.') | ForEach-Object { $_.QueueName.ToLowerInvariant() }
$missing = @($queueNames | Where-Object { $existing -notcontains ("private$\" + $_) })
if ($missing.Count -gt 0) {
    throw "Queues missing after setup: $($missing -join ', ')"
}

Write-Host "All $($queueNames.Count) queues ready. Full control: $($fullControlFor -join ', ')" -ForegroundColor Green
if ($remoteAccts.Count) { Write-Host "Remote send/peek/receive: $($remoteAccts -join ', ')" -ForegroundColor Green }
