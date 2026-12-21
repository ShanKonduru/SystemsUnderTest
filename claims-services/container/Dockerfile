# escape=`
# The Harbor "appliance" image (DESIGN.md section 15): MSMQ, the four Windows services,
# SQLite on a volume, and the monitoring API serving the UI, in one Windows Server Core container.
#
# Build from the repository root after scripts\Build-Dist.ps1 (the payload in dist\ is built
# on the host: no compiler or Node.js in the image):  docker compose build
# Needs Docker Desktop in Windows-containers mode (DESIGN.md section 15.7).

FROM mcr.microsoft.com/windows/servercore:ltsc2022
SHELL ["powershell", "-NoProfile", "-Command", "$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue';"]

# 1. MSMQ (workgroup mode: private queues only), reachable by IP from the host and other
#    containers (IgnoreOSNameValidation: accept DIRECT=TCP:<ip> addressing).
RUN Enable-WindowsOptionalFeature -Online -FeatureName MSMQ-Server -All -NoRestart | Out-Null; `
    New-Item -Path HKLM:\SOFTWARE\Microsoft\MSMQ\Parameters -Force | Out-Null; `
    New-ItemProperty -Path HKLM:\SOFTWARE\Microsoft\MSMQ\Parameters -Name IgnoreOSNameValidation `
        -Value 1 -PropertyType DWord -Force | Out-Null

# 2. Python for the monitoring API (and Setup-Db.ps1's sqlite3): the official python.org
#    installer, pinned, accepted only with a valid Authenticode signature from the Python
#    Software Foundation, installed to a fixed folder (HC_PYTHON_HOME).
ARG PYTHON_VERSION=3.12.10
ENV HC_PYTHON_HOME=C:\Python312
# (Single quotes only: double quotes would need escaping through the JSON SHELL form.)
RUN $url = 'https://www.python.org/ftp/python/' + $env:PYTHON_VERSION + '/python-' + $env:PYTHON_VERSION + '-amd64.exe'; `
    Invoke-WebRequest -Uri $url -OutFile C:\python-installer.exe -UseBasicParsing; `
    $sig = Get-AuthenticodeSignature C:\python-installer.exe; `
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') { `
        throw ('python installer signature: ' + $sig.Status + ' ' + $sig.SignerCertificate.Subject) }; `
    Start-Process C:\python-installer.exe -Wait -ArgumentList '/quiet', 'InstallAllUsers=1', ('TargetDir=' + $env:HC_PYTHON_HOME), `
        'PrependPath=0', 'Include_test=0', 'Include_launcher=0', 'Include_doc=0'; `
    Remove-Item C:\python-installer.exe; `
    & (Join-Path $env:HC_PYTHON_HOME 'python.exe') --version

# 3. Application payload (scripts\Build-Dist.ps1 -> dist\)
ENV HARBOR_HOME=C:\Harbor
COPY dist/services/ C:/Harbor/bin/
COPY dist/ui/       C:/Harbor/ui/
COPY dist/api/      C:/Harbor/api/
COPY dist/db/       C:/Harbor/db/
COPY dist/scripts/  C:/Harbor/scripts/
COPY dist/config/   C:/Harbor/config/
COPY container/entrypoint.ps1 C:/Harbor/
RUN & (Join-Path $env:HC_PYTHON_HOME 'python.exe') -m pip install --no-cache-dir --disable-pip-version-check C:\Harbor\api

# Database, config, logs and the EDI drop folders (edi\inbox ...) live on the volume.
VOLUME C:/ProgramData/HarborClaims
# 8000: API + UI. 1801: MSMQ. 135, 2101, 2103, 2105: MSMQ RPC (remote peek and receive).
EXPOSE 8000 1801 135 2101 2103 2105
ENTRYPOINT ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "C:\\Harbor\\entrypoint.ps1"]
