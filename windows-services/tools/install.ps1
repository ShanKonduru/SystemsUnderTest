<#
.SYNOPSIS
  Installs one Harbor Mutual service as a real Windows service (run as Administrator).
.EXAMPLE
  tools\install.ps1 -Service DocumentIntake -Start
  tools\install.ps1 -Service NotificationRelay -Name HarborRelayTest -Arguments '--port 18723 --reset' -Start
#>
param(
    [Parameter(Mandatory)][ValidateSet('DocumentIntake', 'PremiumScheduler', 'NotificationRelay', 'ServiceMonitor')]
    [string]$Service,
    [string]$Name = "Harbor$Service",
    [string]$Arguments = '',
    [ValidateSet('Automatic', 'Manual', 'Disabled')][string]$StartupType = 'Manual',
    [switch]$Start
)
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot "..\bin\$Service\Harbor$Service.exe" | Resolve-Path
if (Get-Service -Name $Name -ErrorAction SilentlyContinue) { throw "A service named $Name is already installed." }
$display = @{ DocumentIntake = 'Document Intake'; PremiumScheduler = 'Premium Scheduler';
              NotificationRelay = 'Notification Relay'; ServiceMonitor = 'Service Monitor' }[$Service]
New-Service -Name $Name -BinaryPathName "`"$exe`" $Arguments".Trim() -DisplayName "Harbor Mutual $display ($Name)" `
    -Description "Harbor Mutual $display (fictitious; a system under test)" -StartupType $StartupType | Out-Null
# The service's queues live in Message Queuing: the SCM starts MSMQ first (unless the service runs with --msmq off).
if ((Get-Service -Name MSMQ -ErrorAction SilentlyContinue) -and $Arguments -notmatch '--msmq[ =]off') {
    sc.exe config $Name depend= MSMQ | Out-Null
}
# Restart after a crash: 5 s, 10 s, then give up for the day.
sc.exe failure $Name reset= 86400 actions= restart/5000/restart/10000// | Out-Null
# A runtime installed per user (dotnet-install.ps1) is invisible to LocalSystem: point the service at it.
$dotnet = (Get-Command dotnet -ErrorAction SilentlyContinue).Source
if (-not $dotnet) { $dotnet = Join-Path $env:USERPROFILE '.dotnet\dotnet.exe' }
$root = Split-Path $dotnet
if ($root -notlike "$env:ProgramFiles*") {
    New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Services\$Name" -Name Environment `
        -PropertyType MultiString -Value @("DOTNET_ROOT=$root") -Force | Out-Null
}
Write-Output "Installed $Name -> $exe $Arguments"
if ($Start) { Start-Service -Name $Name; Write-Output "Started $Name" }
