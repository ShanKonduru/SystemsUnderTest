<#
.SYNOPSIS
  Message Queuing (MSMQ) for the Harbor Mutual services: install it, list the queues, create or remove them.
.DESCRIPTION
  The services make their own queues when they start (or with --create-queues); this is for a machine's setup and
  clean-up. Queues are private and transactional: .\private$\<prefix>.<name>, prefix "harbor" by default.
.EXAMPLE
  tools\msmq.ps1 -Install                 # the MSMQ Windows feature (Administrator)
  tools\msmq.ps1 -List                    # the harbor.* queues and the messages waiting
  tools\msmq.ps1 -Create                  # every service's queues, through the services' --create-queues
  tools\msmq.ps1 -Remove -Prefix suite-1a2b3c4d
#>
param(
    [switch]$Install,
    [switch]$List,
    [switch]$Create,
    [switch]$Remove,
    [string]$Prefix = 'harbor'
)
$ErrorActionPreference = 'Stop'

if ($Install) {
    if (Get-Command Install-WindowsFeature -ErrorAction SilentlyContinue) {
        Install-WindowsFeature -Name MSMQ-Server | Out-Null          # Windows Server
    } else {
        Enable-WindowsOptionalFeature -Online -FeatureName MSMQ-Server -All -NoRestart | Out-Null   # Windows 10/11
    }
    Start-Service MSMQ
    Get-Service MSMQ | Format-Table -AutoSize Name, Status, StartType
}

$mine = "\private`$\$Prefix.".ToLowerInvariant()
function Get-HarborQueue {
    @((New-Object -ComObject MSMQ.MSMQApplication).PrivateQueues) | Where-Object { $_ -and $_.ToLowerInvariant().Contains($mine) }
}

if ($Create) {
    foreach ($svc in 'DocumentIntake', 'PremiumScheduler', 'NotificationRelay', 'ServiceMonitor') {
        $exe = Join-Path $PSScriptRoot "..\bin\$svc\Harbor$svc.exe"
        & $exe --create-queues --msmq $Prefix
        if ($LASTEXITCODE) { throw "$svc could not create its queues (exit $LASTEXITCODE)" }
    }
}

if ($List -or $Create) {
    foreach ($path in Get-HarborQueue) {
        $info = New-Object -ComObject MSMQ.MSMQQueueInfo
        $info.PathName = $path
        $queue = $info.Open(32, 0)                                   # peek access
        $n = 0
        $m = $queue.PeekCurrent($false, $false, 0)
        while ($m) { $n++; $m = $queue.PeekNext($false, $false, 0) }
        $queue.Close()
        [pscustomobject]@{ Queue = $path; Messages = $n }
    }
}

if ($Remove) {
    foreach ($path in Get-HarborQueue) {
        $info = New-Object -ComObject MSMQ.MSMQQueueInfo
        $info.PathName = $path
        $info.Delete()
        Write-Output "Removed $path"
    }
}
