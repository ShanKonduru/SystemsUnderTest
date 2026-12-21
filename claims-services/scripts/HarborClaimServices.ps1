# Shared definitions for the service scripts (dot-sourced; not meant to be run directly).
# DESIGN.md section 11. Pipeline order: File Ingest -> Intake -> Validator -> Adjudicator.
# Stop-All.ps1 stops them in this order (front door first); Start-All.ps1 starts them in reverse.

# Input: the queue the service receives from. Outputs: the queues it sends to (section 3; every
# message-loop service can send a bad or poison message to harbor.claims.error).
$HarborClaimServices = @(
    [pscustomobject]@{ Name = 'HarborClaimFileIngest';  Exe = 'ClaimFileIngestSvc.exe';  Input = $null
                       Outputs = @('harbor.claims.intake') }
    [pscustomobject]@{ Name = 'HarborClaimIntake';      Exe = 'ClaimIntakeSvc.exe';      Input = 'harbor.claims.intake'
                       Outputs = @('harbor.claims.validate', 'harbor.claims.error') }
    [pscustomobject]@{ Name = 'HarborClaimValidator';   Exe = 'ClaimValidatorSvc.exe';   Input = 'harbor.claims.validate'
                       Outputs = @('harbor.claims.adjudicate', 'harbor.claims.result', 'harbor.claims.error') }
    [pscustomobject]@{ Name = 'HarborClaimAdjudicator'; Exe = 'ClaimAdjudicatorSvc.exe'; Input = 'harbor.claims.adjudicate'
                       Outputs = @('harbor.claims.result', 'harbor.claims.error') }
)

$DefaultBinDir = Join-Path (Split-Path -Parent $PSScriptRoot) 'services\build\Release\bin'

function Test-IsAdmin {
    $p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Assert-Admin([string]$Script) {
    if (-not (Test-IsAdmin)) {
        throw "$Script needs an elevated shell (Run as administrator): it changes Windows services."
    }
}

# The installed Harbor services, in pipeline order.
function Get-InstalledHarborClaimServices {
    foreach ($svc in $HarborClaimServices) {
        $s = Get-Service -Name $svc.Name -ErrorAction SilentlyContinue
        if ($s) { $s }
    }
}

# --- Letting one account control the services without admin rights ---------------------------
# By default only administrators can start or stop a service. Test tools that drive the services
# run as a normal user, so Install-Services.ps1
# grants one account these rights on the Harbor services only (nothing else changes):
#   CC query config, LC query status, SW enumerate dependents, RP start, WP stop,
#   DT pause/continue, LO interrogate, CR user-defined control, RC read permissions.
# Reinstalling a service resets its permissions, so the grant is part of every install.
$ServiceControlRights = 'CCLCSWRPWPDTLOCRRC'

# Pure string function: the service security descriptor (SDDL) with an allow entry for $Sid
# added to the end of its DACL (before the SACL, if any). Unchanged if the entry is there.
function Add-ServiceControlAce([string]$Sddl, [string]$Sid) {
    if ($Sddl -notmatch 'D:') { throw "not a security descriptor with a DACL: '$Sddl'" }
    if ($Sid -notmatch '^S-1-[0-9-]+$') { throw "not a SID: '$Sid'" }
    $ace = "(A;;$ServiceControlRights;;;$Sid)"
    if ($Sddl.Contains($ace)) { return $Sddl }
    $sacl = $Sddl.IndexOf('S:')
    if ($sacl -gt $Sddl.IndexOf('D:')) { return $Sddl.Substring(0, $sacl) + $ace + $Sddl.Substring($sacl) }
    return $Sddl + $ace
}

function Resolve-AccountSid([string]$Account) {
    try {
        return (New-Object Security.Principal.NTAccount($Account)).Translate([Security.Principal.SecurityIdentifier]).Value
    } catch {
        throw "Unknown account '$Account' (use DOMAIN\user or COMPUTER\user)"
    }
}

# A service's security descriptor (SDDL). Reading it needs no admin rights.
# The whole output is collected before it is filtered: a pipeline that stops early
# (Select-Object -First 1) kills sc.exe, and $LASTEXITCODE is then -1.
function Get-ServiceSddl([string]$ServiceName) {
    $lines = @(& sc.exe sdshow $ServiceName)
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "sc.exe sdshow $ServiceName failed (exit $code): $($lines -join ' ')" }
    $sddl = @($lines | Where-Object { $_ -match 'D:' })
    if ($sddl.Count -eq 0) { throw "sc.exe sdshow $ServiceName returned no security descriptor" }
    return $sddl[0].Trim()
}

# Grants $Account start/stop/query on one installed service. Needs an elevated shell.
# Returns $true if the permissions changed, $false if the account already had them.
function Grant-ServiceControlTo([string]$ServiceName, [string]$Account) {
    $sid = Resolve-AccountSid $Account
    $current = Get-ServiceSddl $ServiceName
    $updated = Add-ServiceControlAce $current $sid
    if ($updated -eq $current) { return $false }
    & sc.exe sdset $ServiceName $updated | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "sc.exe sdset $ServiceName failed (exit $LASTEXITCODE)" }
    return $true
}

# The account running this shell (with UAC, the same login as the normal shell).
function Get-CurrentAccount { return [Security.Principal.WindowsIdentity]::GetCurrent().Name }

# After DeleteService the SCM may keep the name for a moment ("marked for deletion").
function Wait-ServiceGone([string]$Name, [int]$TimeoutSec = 15) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while (Get-Service -Name $Name -ErrorAction SilentlyContinue) {
        if ((Get-Date) -gt $deadline) {
            throw "$Name is still registered $TimeoutSec s after removal (close services.msc and retry)"
        }
        Start-Sleep -Milliseconds 200
    }
}

# --- Least privilege: each service under its own virtual account (Install-Services.ps1 -Account Virtual)
# A virtual account "NT SERVICE\<service name>" exists for every installed service, has no password
# and no rights of its own. The service then gets only what it uses (DESIGN.md section 11):
#   - read and execute on the folder with its executable,
#   - modify on the data folder (config.ini, claims.db and its WAL files, logs, the edi folders),
#   - on MSMQ: receive and peek on its own input queue, send on the queues it writes to, nothing else.
function Get-VirtualAccount([string]$ServiceName) { return "NT SERVICE\$ServiceName" }

# Pure: the MSMQ rights one service needs, as objects { Queue; Rights } (rights are names of
# System.Messaging.MessageQueueAccessRights values).
function Get-ServiceQueueRights([string]$ServiceName) {
    $svc = $HarborClaimServices | Where-Object { $_.Name -eq $ServiceName }
    if (-not $svc) { throw "unknown Harbor service '$ServiceName'" }
    $out = @()
    if ($svc.Input) {
        $out += [pscustomobject]@{ Queue = $svc.Input; Rights = @('ReceiveMessage', 'PeekMessage', 'GetQueueProperties') }
    }
    foreach ($q in $svc.Outputs) {
        $out += [pscustomobject]@{ Queue = $q; Rights = @('WriteMessage', 'GetQueueProperties') }
    }
    return $out
}

# Grants one service's virtual account what it needs (see above). Needs an elevated shell and
# the service installed (the virtual account only resolves for an existing service).
function Grant-VirtualAccountAccess([string]$ServiceName, [string]$BinDir, [string]$DataDir) {
    $account = Get-VirtualAccount $ServiceName
    [void](Resolve-AccountSid $account)
    $out = & icacls.exe $BinDir /grant "${account}:(OI)(CI)RX" /C 2>&1
    if ($LASTEXITCODE -ne 0) { throw "icacls $BinDir failed: $out" }
    # /T: claims.db-wal / -shm and logs that already exist (made by LocalSystem) need it too.
    $out = & icacls.exe $DataDir /grant "${account}:(OI)(CI)M" /T /C 2>&1
    if ($LASTEXITCODE -ne 0) { throw "icacls $DataDir failed: $out" }
    Add-Type -AssemblyName System.Messaging
    foreach ($grant in Get-ServiceQueueRights $ServiceName) {
        $path = ".\private$\$($grant.Queue)"
        if (-not [System.Messaging.MessageQueue]::Exists($path)) { throw "queue $path does not exist (run Setup-Msmq.ps1)" }
        $rights = [System.Messaging.MessageQueueAccessRights]0
        foreach ($r in $grant.Rights) { $rights = $rights -bor [System.Messaging.MessageQueueAccessRights]$r }
        (New-Object System.Messaging.MessageQueue($path)).SetPermissions(
            $account, $rights, [System.Messaging.AccessControlEntryType]::Allow)
    }
}

# Runs an installed service under its virtual account (no password). Needs an elevated shell.
function Set-ServiceVirtualAccount([string]$ServiceName) {
    $out = & sc.exe config $ServiceName obj= (Get-VirtualAccount $ServiceName) 2>&1
    if ($LASTEXITCODE -ne 0) { throw "sc.exe config $ServiceName obj= failed (exit $LASTEXITCODE): $out" }
}
