# claims-services

Harbor Mutual's legacy claims pipeline: four C++20 Windows services that take X12 837P health care claims
through MSMQ and SQLite, with a FastAPI monitoring API and an Angular 20 monitoring UI. A system under test
for black-box test platforms, built from the public X12 standard. The design and the binary message contract
are in [DESIGN.md](DESIGN.md) (queues §3, messages §4, rules §6, API §8, configuration §11).

```
837 file ─► edi\inbox ─► File Ingest ─► harbor.claims.intake ─► Intake ─► harbor.claims.validate ─► Validator
          ─► harbor.claims.adjudicate ─► Adjudicator ─► harbor.claims.result        (bad messages ─► harbor.claims.error)
```

## On this machine

| What | Name |
|---|---|
| Windows services | `HarborClaimFileIngest`, `HarborClaimIntake`, `HarborClaimValidator`, `HarborClaimAdjudicator` |
| Executables | `ClaimFileIngestSvc.exe`, `ClaimIntakeSvc.exe`, `ClaimValidatorSvc.exe`, `ClaimAdjudicatorSvc.exe`, `hcqtool.exe` |
| MSMQ queues (private, transactional) | `harbor.claims.intake`, `.validate`, `.adjudicate`, `.result`, `.error` |
| Data folder | `C:\ProgramData\HarborClaims\` (`config.ini`, `claims.db`, `logs\`, `edi\inbox\processing\archive\rejected`) |
| Event Log sources | `HarborClaims.FileIngest`, `HarborClaims.Intake`, `HarborClaims.Validator`, `HarborClaims.Adjudicator` |
| Monitoring API and UI | `http://127.0.0.1:8740` (`Start-UI.ps1`); Angular dev server `http://localhost:4240` |
| Container (optional) | `docker compose up`: `harbor-claims`, host port 8740 (`HC_UI_PORT`) |

None of these overlap the `windows-services` app (`Harbor*` services on 8721-8724, its own `harbor.*` queues).

## Build, set up, test

Needs Windows, the Visual Studio C++ build tools (`Build-Services.ps1` finds them with vswhere; CMake and
Ninja come with them), MSMQ, Python 3.12 and Node 20.19+.

```bat
cd claims-services
powershell -ExecutionPolicy Bypass -File scripts\Check-Prereqs.ps1
powershell -ExecutionPolicy Bypass -File scripts\Setup-Msmq.ps1           :: the five queues (-Purge empties them)
powershell -ExecutionPolicy Bypass -File scripts\Setup-Db.ps1             :: data folder, claims.db (-Reset)
powershell -ExecutionPolicy Bypass -File scripts\Build-Services.ps1 -Test :: services\build\Release\bin, then ctest
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e "api[dev]" -r tests\requirements.txt
cd api   && ..\.venv\Scripts\python -m pytest -q && ..\.venv\Scripts\python -m ruff check claimsapi tests && ..\.venv\Scripts\python -m mypy
cd ..\tests && ..\.venv\Scripts\python -m pytest -q
cd ..\ui  && npm ci && npm run test:ci && npm run build
```

Any service runs without admin rights in the foreground with `--console`. Installing them as Windows
services needs an elevated shell: `scripts\Install-Services.ps1 -Start` (`Stop-All.ps1`, `Start-All.ps1`,
`Uninstall-Services.ps1`). The ctest label `msmq` and the pytest markers `msmq`, `admin`, `devbox` and
`integration` mark the tests that need MSMQ, an elevated shell, this machine or real processes; tests
without the rights or components they need skip.

Code coverage of the C++ services: `scripts\Coverage-Services.ps1` (needs the Visual Studio code coverage
collector) checks `services\coverage-thresholds.json`.

## Test hooks

`[test_hooks]` in `config.ini` injects faults (crash after the database or queue commit, failed sends or
commits, a delay before the commit) for resilience tests. It is off by default and ignored unless enabled.
