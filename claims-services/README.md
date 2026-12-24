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

## Planted defects

Eight deliberate bugs a test platform can switch on to prove its tests catch them, all off by default:
`CLAIMSVC_DEFECTS=units_ignored,coinsurance_truncates` (environment, wins when set) or `[defects] enabled = ...`
in `config.ini`. An unknown name stops the service at start (exit code 3) and lists the known ones;
`hcqtool defects` prints them. A service with defects on logs a warning when it starts.

| Defect | Service | What goes wrong | Caught by |
|---|---|---|---|
| `coverage_end_exclusive` | Validator | V003 treats the last day of coverage as outside it: a claim on that day is rejected | `test_a_service_on_the_last_day_of_coverage_is_covered` |
| `timely_filing_off_by_one` | Validator | V007 rejects a claim exactly `timely_filing_days` old | `test_a_claim_exactly_at_the_filing_limit_is_accepted` |
| `duplicate_ignores_provider` | Validator | V008 ignores the provider: the same patient, CPT and date from another provider is rejected as a duplicate | `test_the_same_service_from_another_provider_is_not_a_duplicate` |
| `units_ignored` | Adjudicator | The allowed amount uses one unit's fee, whatever the units | `test_the_allowed_amount_is_the_fee_times_the_units` |
| `coinsurance_truncates` | Adjudicator | Coinsurance rounds down instead of half-up (a cent off; still balances) | `test_coinsurance_rounds_half_up_to_the_cent` |
| `deductible_not_applied` | Adjudicator | The deductible used is never taken off the patient's remaining deductible | `test_the_deductible_used_comes_off_the_patients_remaining_deductible` |
| `self_payer_uses_deductible` | Adjudicator | A SELF claim uses the patient's deductible (and takes it off) | `test_a_self_pay_claim_leaves_the_deductible_alone` |
| `duplicate_submission_forwarded` | Intake | A resubmitted claim that is already past RECEIVED is forwarded again instead of recorded as `DUPLICATE_SUBMISSION`, so its result is published twice | `test_a_resubmitted_finished_claim_is_not_processed_again` |

`tests\integration\test_business_rules.py` has a test marked `catches(<defect>)` for each one, and
`python tools\defect_matrix.py` proves the tests pass with no defects and each defect makes its test fail
(`--full`: each defect against the whole MSMQ integration suite).
