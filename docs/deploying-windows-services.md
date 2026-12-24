# Deploying the Windows services and MSMQ queues

SystemsUnderTest has two sets of Windows services that talk over MSMQ, and each deploys with its own scripts. Both
can run on the same machine: they share no service names, queues, data folders or ports.

| App | Folder | Services | Built with | Queues | Ports |
|---|---|---|---|---|---|
| Harbor Mutual Windows services | `windows-services/` | `HarborDocumentIntake`, `HarborPremiumScheduler` | .NET 8 | `harbor.documents*`, `harbor.billing.*` | 8721, 8722 |
| | | `HarborNotificationRelay`, `HarborServiceMonitor` | .NET 10 | `harbor.notifications*` | 8723, 8724 |
| Harbor claims pipeline | `claims-services/` | `HarborClaimFileIngest`, `HarborClaimIntake`, `HarborClaimValidator`, `HarborClaimAdjudicator` | C++20 (MSVC) | `harbor.claims.*` (5 queues) | 8740 (monitoring API and UI) |

All queues are local, private and transactional. Every command below runs from a checkout of the repo on Windows
10/11 or Windows Server; steps marked *elevated* need an Administrator shell.

## One-time machine setup

Each machine needs MSMQ, plus the toolchain of the app you deploy. Check with
`claims-services\scripts\Check-Prereqs.ps1`, which reports each item as OK or FAIL.

| Need | For | How |
|---|---|---|
| MSMQ (Message Queuing) | both | *Elevated:* `powershell -File windows-services\tools\msmq.ps1 -Install` (Windows 10/11 or Server), or `Enable-WindowsOptionalFeature -Online -FeatureName MSMQ-Server -All` then `Start-Service MSMQ` |
| .NET 10 SDK | building windows-services | Also builds the .NET 8 projects; no separate .NET 8 SDK |
| .NET 8 and .NET 10 ASP.NET Core runtimes | running windows-services | Both are needed: two services target each |
| Visual Studio C++ build tools (MSVC, CMake, Ninja) | building claims-services | Found through vswhere; CMake and Ninja come with the build tools |
| Python 3.12 | claims-services database setup, API and tests; windows-services tests | `py -3.12` |
| Node 20.19+ | claims-services monitoring UI | Only to rebuild or test the UI |

A .NET runtime installed per user (under `%USERPROFILE%\.dotnet`) is invisible to LocalSystem; `install.ps1`
handles that by pointing the service's `DOTNET_ROOT` at it.

## Deploy windows-services (.NET 8 and .NET 10)

One build script and one install script cover all four services, whichever .NET version each targets. Run
everything from `windows-services`.

| Service | .NET | Windows service name | Port | Reads | Writes |
|---|---|---|---|---|---|
| Document Intake | 8 | `HarborDocumentIntake` | 8721 | `harbor.documents` | `harbor.documents.outcomes` |
| Premium Scheduler | 8 | `HarborPremiumScheduler` | 8722 | `harbor.billing.payments` | `harbor.billing.invoices`, `harbor.notifications` |
| Notification Relay | 10 | `HarborNotificationRelay` | 8723 | `harbor.notifications` | `harbor.notifications.dead` |
| Service Monitor | 10 | `HarborServiceMonitor` | 8724 | (checks the others) | `harbor.notifications` (alerts) |

### Steps

1. Build all four into `bin\<Service>\Harbor<Service>.exe`: `build.bat`
2. Optional: check each one's business rules, for example `bin\DocumentIntake\HarborDocumentIntake.exe --self-test`
3. Optional: create the queues with `powershell -File tools\msmq.ps1 -Create`. Each service also creates its own
   queues when it starts.
4. *Elevated:* register and start each service:

   ```bat
   powershell -File tools\install.ps1 -Service DocumentIntake    -Start
   powershell -File tools\install.ps1 -Service PremiumScheduler  -Start
   powershell -File tools\install.ps1 -Service NotificationRelay -Start
   powershell -File tools\install.ps1 -Service ServiceMonitor    -Start
   ```

`install.ps1` sets startup to Manual (`-StartupType Automatic` to change it), makes the service depend on MSMQ, and
restarts it 5 s and then 10 s after a crash, then stops trying for the day. `-Name` and `-Arguments` install a
second copy beside the first, for example `-Name HarborRelayTest -Arguments '--port 18723 --reset'`.

### Check it works

- `curl http://127.0.0.1:8721/health` (and 8722-8724) reports `"mode": "service"`, the `framework` (.NET 8.0.x or
  .NET 10.0.x) and `msmq: on`.
- `GET /api/queues` on each service lists its queues and the messages waiting; `tools\msmq.ps1 -List` shows every
  `harbor.*` queue.
- `GET http://127.0.0.1:8724/api/status` on the Service Monitor checks the other three over HTTP, through the service
  manager and by queue backlog, and reports ok, degraded or down.
- A diagram of the services and queues is in [`windows-services/docs/msmq-map.html`](../windows-services/docs/msmq-map.html).

### Day to day

| Task | How |
|---|---|
| Start or stop | `Start-Service` / `Stop-Service HarborDocumentIntake` (and the others) |
| Rebuild | Stop the services first (a running .exe is locked), then `build.bat`, then start them |
| Remove a service | *Elevated:* `powershell -File tools\uninstall.ps1 -Name HarborDocumentIntake` |
| Delete queues | `powershell -File tools\msmq.ps1 -Remove [-Prefix p]` |
| Run without installing | `bin\NotificationRelay\HarborNotificationRelay.exe --reset --sandbox-token t`: same code, console mode, no admin; Ctrl+C stops it |

Document Intake and Premium Scheduler stay on .NET 8 on purpose, to mirror a mixed .NET 8/10 fleet; don't retarget
them.

## Deploy claims-services (C++ claims pipeline)

Four C++ services process X12 837P claim files in a chain: File Ingest picks up files from the inbox, then Intake,
Validator (rules V001-V008) and Adjudicator pass each claim along over `harbor.claims.intake`, `.validate`,
`.adjudicate`, `.result` and `.error`. Run everything from `claims-services`, each script as
`powershell -ExecutionPolicy Bypass -File scripts\<name>.ps1`.

### Steps

1. Build the services into `services\build\Release\bin` and run the C++ tests: `Build-Services.ps1 -Test`
2. Create the five private transactional queues: `Setup-Msmq.ps1`
3. Create the data folder `C:\ProgramData\HarborClaims` with `config.ini`, `claims.db` and its seed data, logs and the
   edi folders (inbox, processing, archive, rejected): `Setup-Db.ps1`
4. *Elevated:* register and start the services: `Install-Services.ps1 -Start`

Step 4 registers `HarborClaimFileIngest`, `HarborClaimIntake`, `HarborClaimValidator` and `HarborClaimAdjudicator`:
automatic start, LocalSystem, dependent on MSMQ, restarted by Windows after a crash. It adds an Event Log source
`HarborClaims.<Service>` for each, and lets your account start and stop the four without admin rights. Options:

- `-GrantControlTo DOMAIN\user` gives that right to another account, such as a test runner's.
- `-Account Virtual` runs each service as its own least-privilege account (`NT SERVICE\<name>`) instead of LocalSystem.
- `-NoGrant` leaves start and stop to administrators only.

### Check it works

- `Start-UI.ps1` serves the monitoring API and UI on http://127.0.0.1:8740: service heartbeats, queue depths, claims,
  files and errors.
- Copy a sample from `input-files\`, such as `demo-accepted.837`, into `C:\ProgramData\HarborClaims\edi\inbox\` and
  watch its claims reach ADJUDICATED.
- Or send one claim straight to the intake queue with `POST /api/claims`.

### Day to day

| Task | How |
|---|---|
| Stop or start all four, in pipeline order | `Stop-All.ps1` / `Start-All.ps1` |
| Rebuild | `Stop-All.ps1`, then `Build-Services.ps1`, then `Start-All.ps1` |
| Empty the queues | `Setup-Msmq.ps1 -Purge` |
| Start again from the seed data | `Setup-Db.ps1 -Reset` |
| Remove the services | *Elevated:* `Uninstall-Services.ps1` |
| Run without installing | Start any service exe with `--console`: foreground, no admin |
| Run as a Windows container | `Build-Dist.ps1`, then `docker compose up -d --build` with Docker Desktop in Windows-containers mode; UI on http://localhost:8740 |

## Testing notes for QE

The test suites leave an installed deployment alone, with one exception:
`claims-services\tests\integration\test_setup_msmq.py` empties the real `harbor.claims.*` queues.

- **Isolation.** The windows-services suite gives each test its own queue prefix (`suite-<hex>`, deleted
  afterwards), data folder and port. The claims-services white-box tests use their own `hctest.*` queues and
  temporary folders.
- **Admin rights.** Installing or removing services and installing MSMQ need an elevated shell. Building, setting up
  queues and the database, console runs, and starting or stopping the claims services after the grant do not. The
  windows-services tests that install real services need Administrator and are skipped without it.
- **Options for the .NET services.** Each also works as an environment variable (`INTAKE_`, `SCHEDULER_`, `RELAY_`
  or `MONITOR_` plus the option name); the command line wins. With `install.ps1`, pass them through `-Arguments`.
    - `--data DIR` and `--port N`: a separate data folder and API port.
    - `--clock yyyy-MM-ddTHH:mm:ss`: a fixed start time for repeatable runs.
    - `--msmq PREFIX`: your own queue prefix; `off` runs on folders and the API only.
    - `--sandbox-token T`: turns on `/sandbox/reset`, `/sandbox/clock` and `/sandbox/shutdown`.
    - `--reset`: start again from the seed data.
    - `--defects a,b`: planted defects, for test runs only.
- **Planted defects.** windows-services has switchable defects (`INTAKE_DEFECTS` and the same for the other three),
  each caught by a tagged test; `python tools\defect_matrix.py` checks that. claims-services has eight
  (`CLAIMSVC_DEFECTS` or `[defects] enabled` in `config.ini`; `hcqtool defects` lists them), each caught by a test in
  `tests\integration\test_business_rules.py`; its own `tools\defect_matrix.py` checks that. Its fault injection
  (`[test_hooks]` in `config.ini`) is separate and also off by default.
- **Rebuilding on a shared machine.** Stop the services first; a running .exe can't be replaced and the build fails.
- **References.** [`windows-services/README.md`](../windows-services/README.md) for the services' behaviour and seed
  data; [`claims-services/DESIGN.md`](../claims-services/DESIGN.md) for queues (section 3), message layout (section
  4), rules (section 6), API (section 8) and config (section 11).
