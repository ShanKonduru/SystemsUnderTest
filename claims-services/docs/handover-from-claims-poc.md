# Hand-over: copy the C++ claims system under test into SystemsUnderTest

From: the claims PoC session (the source repo, **frozen**, read-only for you)
To: SystemsUnderTest session (repo C:\myprojects\SystemsUnderTest)
Source commit: 34eca4f (HEAD of main, 2026-12-21)
Decision (user, 2026-12-21): **COPY**. The source repo stays intact and frozen. Nothing is deleted or re-pointed there.
Each session commits only in its own repo. Read from the source; never write to it, never stop/start/uninstall
its installed services or purge its queues.

## 1. What the system is
Four C++20 Windows services, a claims pipeline for X12 837P healthcare claims (built from the public X12 standard,
no client code):

File Ingest (inbox folder of 837 files) → Intake → Validator (rules V001-V008) → Adjudicator (payment formula)
over five private transactional MSMQ queues (claims.intake, .validate, .adjudicate, .result, .error), with a SQLite
database, a FastAPI monitoring API and an Angular 20 monitoring UI. The design spec is `AUT_DESIGN.md`
(binary message contract in §4, rules in §6, API in §8, config in §11).

## 2. Copy (suggested target: `claims-services/` beside `windows-services/`)
| Source | What | Notes |
|---|---|---|
| `aut/services/` (CMakeLists, common/, file_ingest/, intake/, validator/, adjudicator/, tools/ (queue tool), third_party/sqlite, tests/) | services, shared host/MSMQ/message loop, GoogleTest tests | `coverage-thresholds.json` too |
| `aut/db/` (schema.sql, seed.sql) | database | seed needs neutral payers, see §4 |
| `aut/config/config.ini` | config template | paths/queues collide, see §5 |
| `aut/api/` (API package + tests) | monitoring API | drop the coverage/agent-runs feature, see §3 |
| `aut/ui/` | Angular monitoring UI | monitoring pages only, see §3 |
| `aut/tests/` (unit, integration) | white-box Python tests of scripts, schema, exes, MSMQ interop | trim per §3 |
| `aut/scripts/`: Build-Services, Check-Prereqs, Setup-Msmq, Setup-Db, Install-Services, Uninstall-Services, Start-All, Stop-All, the shared service-definitions script, Grant-ServiceControl, Coverage-Services, coverage_report.py, Build-Dist, Start-UI | build, set-up, install | |
| `AUT_DESIGN.md` | spec | remove the harness/agents/console sections or mark them out of scope |
| `input-files/*.837`, `demo-not-x12.edi` | sample files | keep `-text` in .gitattributes (byte-exact) |
| `container/`, `docker-compose.yml` (optional) | Windows container image | check they do not pull in harness/ |

## 3. Leave out (test tooling, not the system under test)
- Everything in `harness/` (black-box harness, agents, console, MCP server) — that belongs with iHarmony.
- Scripts: Start-Console.ps1, Start-TestStudio.ps1, Run-Tests.ps1, Run-All.ps1, New-TestReport.ps1, Install-AgentsRunner.ps1, KeepAwake.ps1 (they install/run the harness).
- UI pages that are test-studio pages: scenarios, scenario-maps, faults-panel, agents, agent-progress, coverage, dotnet-scenarios, the FAQ tab (faq-content.ts) and `core/console.service.ts`. Keep dashboard, claims, claim-detail, queues, errors, files, file-detail, submit.
- API: the coverage module + `/api/coverage` and the `agent_runs_dir` setting (read harness/.agent-runs).
- Tests: `aut/tests/integration/test_start_test_studio.py`; prune docstrings that point at harness/.
- Docs: all of `docs/`. **Never** copy `docs/Claims-Manager-Standards-Reference.html` (cleaned copy of a client page).
- `.env`, `.env.example` values, CI workflows (rewrite for SystemsUnderTest's CI instead).

## 4. Neutralise in the copy (SystemsUnderTest is the fictitious Harbor Mutual)
- No client name anywhere. `aut/tests/unit/test_no_client_name.py` builds the client name from pieces; do **not**
  copy it as is. If you want the guard, write your own list there.
- Payer brands → neutral codes (same mapping iHarmony used; binary contract unchanged, plan codes ≤ 8 chars, c_char*8):
  payers PAYER-A, PAYER-B, GOVT-B; plans PA-PPO, PA-HMO, PB-PPO, PB-HMO, GB-PARTB; SELF stays. Found in: db/seed.sql, AUT_DESIGN.md, input-files/*.837, ui core/claim-generator.ts
  and testing/fixtures.ts, and ~25 test files (C++ tests incl. edi_test_files.h, api tests, aut/tests). Afterwards
  no payer brand name may be left.
- Branding: the source's vendor brand and its abbreviations (service names, data folder, API and UI package names,
  env vars, message magic). Rename to Harbor naming if you like; note the message magic is part of the §4 binary contract (change it everywhere at once).

## 5. Collisions on this machine (both copies will run here)
The source repo's services are INSTALLED and running here, and its nightly runner uses them. The copy must not share:
- Windows service names (see the shared service-definitions script)
- queue names (`private$\claims.*`) — use a prefix, e.g. `harbor.claims.*`
- the data folder under `C:\ProgramData\` (db, logs, edi inbox/processing/archive/rejected)
- Event Log sources, API port (source uses 8000/8080; Docker holds 8000/8010 here; console 8077), UI port
Change config.ini, Setup-Msmq.ps1, Setup-Db.ps1, Install-Services.ps1, the service-definitions script, the API settings and
the tests that hard-code these together.

## 6. Build and test
Needs: Windows, MSVC (VS 2022 Build Tools, C++ workload), CMake ≥ 3.25, MSMQ installed (it is, on this machine),
Python 3.12, Node 20+ for the UI.
- `powershell -ExecutionPolicy Bypass -File aut\scripts\Check-Prereqs.ps1`
- `Setup-Msmq.ps1` and `Setup-Db.ps1` (no admin once MSMQ is installed; `-Purge` / `-Reset`)
- `Build-Services.ps1 -Test` → build\Release\bin (ClaimFileIngestSvc, ClaimIntakeSvc, ClaimValidatorSvc,
  ClaimAdjudicatorSvc, the queue tool). Static CRT (/MT). Run any exe with `--console` without admin.
- C++ tests: ctest in build (label `msmq` = needs MSMQ).
- Python: `pip install -e "aut/api[dev]"`; `pytest` in aut/api and in aut/tests (markers msmq, admin, devbox,
  integration; 60 s timeout per test; `xfail_strict`). Use `--basetemp` in a private temp dir.
- UI: `npm ci`, `npm run test:ci`, `npm run build`.
Known: non-elevated, reading the system dead-letter queue gives Access denied.
SystemsUnderTest's own rule is a 95% coverage gate per project; the source has its own thresholds in
`aut/services/coverage-thresholds.json` — decide which applies.

## 7. Parity to report back
Per test file: copied / left out (why) / passing. The source has ~670 test functions under aut/ (C++ TEST/TEST_F
plus Python). Report totals per suite (ctest, aut/api, aut/tests, UI) against a run of the same suites at 34eca4f.

## 8. After the copy (open, user decides)
- Whether the claims services get planted defects in SystemsUnderTest's `*_DEFECTS` style (the source uses
  `[test_hooks]` fault injection instead; keep both off by default).
- Whether iHarmony's x12-claims pack / TruAssure target the SystemsUnderTest copy.
