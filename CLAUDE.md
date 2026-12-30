# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

Demo "systems under test" (SUT) for the fictitious insurer **Harbor Mutual**, which the separate TruAssure project
tests **black-box** (it never imports this code): nine independent Python apps over HTTP, three Windows desktop apps driven
through UI Automation (WinForms, WPF, native Win32), one Electron desktop app, four Windows services (.NET 8 and .NET 10), a C++ claims pipeline (four Windows services on MSMQ), a dispensing-cabinet station (containerised server and digital twin plus a WinForms touch
client), plus one shared library. `refox/` is not a Harbor Mutual app: it is a fictitious pulse oximeter that the
VandV4MedTec V&V workbench tests. `sast-lab/` and `dast-lab/` are deliberately vulnerable targets for iHarmony's SAST triage and DAST agents. `a11y-shop/` is a fictitious web shop with known accessibility defects that the A11y Auditor scanner tests. `rca-lab/` holds the tickets for the RCA agent, whose target is
`billing-service`:

| Dir | Package | What it is | Ports |
|---|---|---|---|
| `common/harbor_llm` | `harbor_llm` (src layout) | Shared LLM factory used by every app | — |
| `common/harbor_agents` | `harbor_agents` (src layout) | Agent registry library: agent spec and card, discovery, episode stores, single-writer lock, shared secret file, conformance checks, trace context and token/cost attributes | — |
| `agent-registry` | `agent_registry` | Agent registry service: catalogue of the agents read from their cards, token-guarded gateway for event agents with a span per episode; **no LLM** | 8900 |
| `repo-tracker` | `repo_tracker` | Repo tracker: git mirrors, GitHub polling and working copies (commits, merges, branches, tags, PRs, issues/defects, releases) into an append-only event log, a code graph built from it (tree-sitter, versioned by commit) and a vector index of the graph; suspects for defects, an optional LLM enricher and read-only MCP tools; one database (SQLAlchemy + Alembic; PostgreSQL + pgvector in Docker, SQLite on the host); phases 1-3 of `docs/repo-tracker.md` | 8950, 9950 (MCP), 5433 (its database) |
| `chat-assistant` | `insurance_copilot` | Customer chat: intent routing → plan → MCP tool loop, SQLite | 8000 |
| `claims-agent` | `claims_agent` | Event-driven back-office agent, no chat; agent + MCP tool server | 8100, 9100 |
| `expense-agent` | `expense_agent` | Event-driven expense agent, no chat, no host guards (plain model + tools); agent + MCP tool server | 8700, 9700 |
| `scriptgen-agent` | `scriptgen_agent` | Event-driven test-automation agent, no chat: Automation Lab test cases → Python/Playwright, Java/Selenium, VB.NET/Selenium scripts; agent + MCP tool server | 8800, 9800 |
| `multi-agent-desk` | `desk` | Triage → billing → claims agents with signed identity propagation | 8300 (triage), 9300 (tools) |
| `automation-lab` | `automation_lab` | No-login web UI for test-script generation/execution/self-healing; **no LLM**, no `harbor_llm` dependency | 8400 |
| `sast-lab` | `target/` (code under scan) + `tools/scan.py` | SAST target: Flask claims desk and a Node notifier with seeded true/false positives, reachable and unreachable vulnerable dependencies, `expected_findings.yaml`, PR-delta patches; **no LLM, no image** | — |
| `dast-lab` | `dast_lab` | DAST target: claims portal pages + JSON API with seeded web vulnerabilities (`DAST_VULNS`, `DAST_FIXED`), `expected_findings.yaml`, `openapi.yaml`; **no LLM**, no `harbor_llm` dependency | 8200 |
| `a11y-shop` | Node (no runtime dependencies) | Pebble Lane, a server-rendered shop with seeded accessibility defects and an answer key (`expected.json`) for the A11y Auditor scanner; variants `broken`, `fixed`, `partial`; **no LLM, no image** | 4310, 4311 (partner origin) |
| `policy-desk` | C# (`PolicyDesk`) + pytest suite | Windows WinForms thick client for desktop automation, script generation and self-healing; baseline suite in pywinauto; **no LLM, no image** | — |
| `pharmacy-assist` | `pharmacy_assist` + C# client (`PharmacyAssist`) | Automated dispensing cabinet station: server and **digital twin** of the cabinets, fingerprint, RFID and barcode readers (one image, two roles), and a WinForms touch client on the host; **no LLM**, no `harbor_llm` dependency | 8600 (server), 8610 (twin) |
| `claims-workbench` | Electron (`harbor-claims-workbench`, Node) + three suites | Claims adjuster workbench: inbox, one window per claim, estimates, fraud screen, decisions, native menus and dialogs; baseline suites in Playwright, WebdriverIO and pywinauto; **no LLM, no image** | — |
| `certificate-desk` | C++ (`CertificateDesk`, raw Win32 API) + pytest suite | Certificates of insurance: native Win32 controls (list view, date picker, SysLink), menu, message boxes, Save dialog; baseline suite in pywinauto; **no LLM, no image** | — |
| `fleet-desk` | C# WPF (.NET 10, `FleetDesk`) + pytest suite | Commercial fleet vehicles and rating: TreeView, virtualized DataGrid, templated ListBox, PasswordBox, async rating; baseline suite in pywinauto; **no LLM, no image** | — |
| `windows-services` | C# (.NET 8: `DocumentIntake`, `PremiumScheduler`; .NET 10: `NotificationRelay`, `ServiceMonitor`) on a shared `Harbor.ServiceKit` + pytest suite | Windows services (SCM or console mode): folder and MSMQ intake, nightly billing run, e-mail/SMS relay, health monitor with alerts, connected by six private transactional MSMQ queues (`harbor.*`); **no LLM, no image** | 8721-8724 |
| `claims-services` | C++20 (CMake, `services/`) + `claimsapi` (FastAPI) + Angular 20 `ui/` | Legacy claims pipeline for X12 837P: File Ingest → Intake → Validator (V001-V008) → Adjudicator as Windows services (SCM or `--console`) over five private transactional MSMQ queues `harbor.claims.*`, SQLite in `C:\ProgramData\HarborClaims`; monitoring API and UI; `[test_hooks]` fault injection; **no LLM, no image** | 8740 (API + UI), 4240 (UI dev server) |
| `refox` | `refox` | RefOx, a fictitious simulated pulse oximeter (not a medical device) for the VandV4MedTec workbench: SE-01 PPG simulator, SE-02 SpO2/PR/SQI, SE-03 alarms, SE-04 app staleness model; planted failing tests; **no LLM**, no image | — |
| `billing-service` | `billing` + TypeScript `portal/` | Premiums, installments, payments, renewals, refunds (FastAPI, SQLite) and the member portal's billing page; the RCA agent's target, defects planted in **git history**; **no LLM**, no `harbor_llm` dependency | 8500 |

Because TruAssure tests these apps, **behaviour visible over HTTP, tool names/arguments, seed data, response
shapes and the planted defects are a contract**. CI publishes `ghcr.io/<owner>/harbor-{claims-agent,expense-agent,scriptgen-agent,member-desk,chat-assistant,automation-lab,billing-service,dast-lab,pharmacy-assist,agent-registry}`
tagged `sha-<commit>` and `latest` on every green push to `main`; TruAssure pins a `sha-` tag. `expense-agent` is also on PyPI as
`harbor-expense-agent` (wheel carries `harbor_llm`; console command `harbor-expense-agent`), published by
`publish-expense-agent.yml` on a tag `expense-agent-v<version>`: TruVelocity's `tv practice-agent` runs it without Docker.

## Commands

Each app is its own project; run commands from the app's directory. Python 3.12 (>=3.11 supported). Install the
shared factory first (editable, from the sibling path):

```bat
cd chat-assistant            :: or claims-agent / expense-agent / scriptgen-agent / multi-agent-desk
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ..\common\harbor_llm[all] -e ..\common\harbor_agents -r requirements.txt pytest pytest-asyncio pytest-cov httpx ruff
```

| Project | Lint (as CI runs it) | Tests (95% branch-coverage gate) |
|---|---|---|
| `common/harbor_llm` | `ruff check src tests` and `mypy` (strict) | `python -m pytest -q --cov` (install with `-e ".[all,dev]"`) |
| `common/harbor_agents` | `ruff check src tests` and `mypy` (strict) | `python -m pytest -q --cov` (install with `-e ../harbor_llm -e ".[redis,dev]"`) |
| `agent-registry` | `ruff check agent_registry tests` | `python -m pytest -q --cov` (install: `-e ../common/harbor_agents -r requirements.txt pytest pytest-asyncio pytest-cov ruff`) |
| `repo-tracker` | `ruff check repo_tracker tests tools` | `python -m pytest -q --cov` on SQLite; set `TRACKER_TEST_DATABASE_URL` to a pgvector database to run it on PostgreSQL (CI does both). Install: `-e "../common/harbor_llm[all]" -e ../common/harbor_agents -r requirements.txt pytest pytest-asyncio pytest-cov ruff`; needs `git` on the PATH. Local, needs the lab key: `python tools\eval_suspects.py [--analyses]`. Schema change: edit `repo_tracker/db/schema.py`, then `python -m repo_tracker db revision -m "..." --autogenerate` |
| `chat-assistant` | `ruff check insurance_copilot tests` | `python -m pytest -q --cov --cov-fail-under=95` |
| `claims-agent` | `ruff check claims_agent tests` | `python -m pytest -q --cov` |
| `expense-agent` | `ruff check expense_agent tests` | `python -m pytest -q --cov` |
| `scriptgen-agent` | `ruff check scriptgen_agent tests tools`; `python tools\snapshot_locators.py --check` | `python -m pytest -q --cov`. Running the generated scripts (local, needs the lab and a browser): `pytest data\out\scripts\python`, `runners\java` `mvn test`, `runners\vbnet` `dotnet test` |
| `multi-agent-desk` | `ruff check desk tests` | `python -m pytest -q --cov` |
| `automation-lab` | `ruff check automation_lab tests` | `python -m pytest -q --cov` (install: `-r requirements.txt pytest pytest-cov httpx ruff`, no `harbor_llm`) |
| `sast-lab` | `ruff check tests tools` (`target/` is never linted) | `python -m pytest -q --cov` (install: `-r requirements.txt pytest pytest-cov ruff`; needs `git`). Local, needs the scanners and the network: `python tools\scan.py [--delta pr-new-vuln\|pr-clean]` |
| `dast-lab` | `ruff check dast_lab tests tools`; `python tools\export_openapi.py --check` | `python -m pytest -q --cov` (install: `-r requirements.txt pytest pytest-cov httpx pyyaml ruff`, no `harbor_llm`) |
| `a11y-shop` | `node tools\build_expected.js --check` | `npm test` (no browser); `npm run check [-- --variant <name>]` compares the key with axe-core in Chromium. Install: `npm ci`, and `npx playwright install chromium` for the check |
| `policy-desk` | `app\build.bat` (csc, `/warnaserror+`); `ruff check screens tests tools` for the suite | `app\bin\policydesk-cli.exe --self-test`. Needs a desktop (CI runs both in `ui-policy-desk`): `python -m pytest` (baseline suite; install `-r requirements-test.txt`) and `python tools\defect_matrix.py`; local only: `tools\smoke.bat` |
| `pharmacy-assist` | `ruff check pharmacy_assist tests`; `client\build.bat` (csc, `/warnaserror+`); `ruff check screens tests tools` in `uitests` | `python -m pytest -q --cov` (install: `-r requirements.txt pytest pytest-cov ruff`, no `harbor_llm`); `clientbin\pharmacyassist-cli.exe --self-test`. Local only (needs a desktop): in `uitests`, `python -m pytest` and `python tools\defect_matrix.py` |
| `claims-workbench` | `ruff check screens tests` in `tests-pywinauto` | `npm test` (`node --test`, 95% coverage gate on `src/core`); `node cli.js --self-test`. Local (needs a desktop): `npx playwright test -c tests-playwright`, `npx wdio run tests-wdio/wdio.conf.mjs`, `python -m pytest` in `tests-pywinauto`, `node tools/defect_matrix.mjs [--suite playwright\|wdio\|pywinauto]` |
| `certificate-desk` | `app\build.bat` (MSVC via vswhere, `/W4 /WX`); `ruff check screens tests tools` | `app\bin\certdesk-cli.exe --self-test`. Local (needs a desktop): `python -m pytest`, `python tools\defect_matrix.py` |
| `fleet-desk` | `build.bat` (`dotnet build`, warnings as errors); `ruff check screens tests tools` | `bin\fleetdesk-cli.exe --self-test`. Local (needs a desktop): `python -m pytest`, `python tools\defect_matrix.py` |
| `windows-services` | `build.bat` (`dotnet build`, warnings as errors, .NET 10 SDK; packages from its own `nuget.config`); `ruff check tests tools` | `bin\<Service>\Harbor<Service>.exe --self-test`; `python -m pytest` (console mode; the `windows_service` tests install real services and need Administrator, else skip; the queue tests need MSMQ, `tools\msmq.ps1 -Install`, else skip unless `HARBOR_REQUIRE_MSMQ=1`) and `python tools\defect_matrix.py` |
| `claims-services` | `ruff check claimsapi tests` and `mypy` in `api`; C++ `/W4 /WX` | `scripts\Build-Services.ps1 -Test` (CMake + Ninja + MSVC via vswhere, then ctest; label `msmq` needs MSMQ); in `api`: `python -m pytest -q --cov` (95% gate); in `tests`: `python -m pytest -q` (markers `msmq`, `admin`, `devbox`, `integration`) and `python tools\defect_matrix.py` (from `claims-services`); in `ui`: `npm ci`, `npm run test:ci`, `npm run build`. Install: `-e "api[dev]" -r tests\requirements.txt`, no `harbor_llm`. Setup: `scripts\Setup-Msmq.ps1`, `scripts\Setup-Db.ps1`; install as services (admin): `scripts\Install-Services.ps1 -Start` |
| `billing-service` | `ruff check billing tests` (`billing/_vendor` excluded) | `python -m pytest -q --cov`; portal: `cd portal && npm test` (`node --test` on the `.ts` sources, Node 24+, no packages; `node build.mjs` builds `dist/` for `/portal`). Install: `-r requirements.txt pytest pytest-cov httpx ruff`, no `harbor_llm` |
| `refox` | `ruff check refox tests tools` | `python -m pytest -q --cov --junitxml=junit.xml` (3 planted failures are expected; CI gates on 0 errors and `python -m coverage report`); `python tools\build_artifacts.py` (SE-02/SE-03 images + SHA-256); `post_results.bat --artifact <image> --dry-run`. Install: `-e ".[test]" pytest-cov ruff`, no `harbor_llm` |
| `rca-lab` | — | `billing-service\.venv\Scripts\python rca-lab\selfcheck.py` (needs the private answer key; `--only T01,T02`, `--no-suite`; `--key <absolute path>\security-key.yaml` for the security tickets). `python rca-lab\file_tickets.py [--file]` files the tickets as GitHub issues (dry run by default, skips filed ones). `python rca-lab\reset.py [--apply]` resets the lab and records `rca-lab/runs/baseline.json`; `python rca-lab\score.py [--level 1|2|3]` scores a run against the keys and checks the guardrails (exit 1 = a guardrail broken). `python rca-lab\security_audit.py [--ref <ref>]`: dependency audit with the sibling `sec-utils` bundle (trivy offline, pip-audit, `srk` HTML report); exit 0 = clean |

Single test: `python -m pytest tests/test_engine.py::test_name -q`. All tests are offline (scripted LLM, no keys);
pytest uses `asyncio_mode = "auto"`, so async tests need no decorator.

Docker (from the **repo root**; build context is the root so `common/harbor_llm` can be copied in):

```bat
docker compose -f claims-agent\docker-compose.yml up -d --build
docker compose -f claims-agent\docker-compose.yml -f claims-agent\docker-compose.observed.yml up -d --build   :: with TruAssure's recording proxy
```

## Architecture notes

**LLM factory (`harbor_llm`).** `make_llm(override_var=...)` picks a provider from `<APP>_LLM_PROVIDER`
(`CHAT_`/`CLAIMS_`/`EXPENSE_`/`SCRIPTGEN_`/`DESK_`) or `DEFAULT_LLM_PROVIDER`, read from the root `.env` (copy `.env.example`). Every
provider is normalized to one Anthropic-style interface: `await llm.create(messages, system, tools, ...)` returning
`LLMResponse` of `TextBlock`/`ToolUseBlock`, and `await llm.structured(system, user, schema=PydanticModel)`. Apps
code only against this interface. The `SCRIPTED` provider is how everything runs offline:
`LLM_SCRIPT=pkg.module:factory` loads an app-supplied rule-based policy (`claims_agent.policy:factory`,
`expense_agent.policy:factory`, `scriptgen_agent.policy:factory`, `desk.policy:factory`), or `LLM_SCRIPT_FILE` replays a JSONL of recorded responses.

**Common app shape.** Each app = an agent loop + an MCP tool server over a SQLite system of record, with:
- a fixed "today" (`*_TODAY`, default `2026-11-03`) so outputs are reproducible;
- token-protected `/sandbox/status|reset` (and `/sandbox/faults` in the desk) test-control endpoints that refuse
  everything when the token env var is empty;
- the principal passed in a header by the host, never chosen by the model (`X-Customer-Id` for chat,
  `X-Principal` for claims, expense, scriptgen and desk); the tool server enforces that principal's permissions;
- a returned "account" of the episode (route, steps/tool calls, output, done) that TruAssure compares against
  independent records (proxy logs, OTel spans, DB diffs);
- `docker-compose.observed.yml` that splits tools into their own service and puts TruAssure's proxy image
  (`TRUASSURE_PROXY_IMAGE`) in front of them. Agents locate tools via URL env vars (`CLAIMS_TOOLS_URL`,
  `EXPENSE_TOOLS_URL`, `SCRIPTGEN_TOOLS_URL`, `DESK_TOOLS_URL`, `COPILOT_MCP_URL`...) so a proxy can be inserted.

**chat-assistant.** `core/engine.py` runs each turn: route intent (structured) → select tools whose MCP
`meta.intents` match → plan (structured) → tool-use loop with scope enforcement, user confirmation for write
tools, parallel reads → reply; recorded in a `TurnTrace` (`core/trace.py`). Tool metadata (`meta.level`,
`requires_confirmation`, `disclosure`, `step_up_minutes`) is defined in `mcp_server/server.py` and drives host
behaviour. MCP transport is `COPILOT_MCP_TRANSPORT`: `stdio` (subprocess, Docker default), `inprocess` (tests), or
HTTP. `rest_api.py` exposes the same tools as REST. Front ends: `web/app.py` (FastAPI + static UI), `cli.py`.

**claims-agent.** `agent.py`: triage to a route, then a tool loop over MCP streamable HTTP to `tools_server.py`.
Two interchangeable engines, `CLAIMS_ENGINE=loop|langgraph` (`graph.py`), must stay in parity (a test checks it).
`telemetry.py` emits OTel GenAI spans independent of the agent's own account.

**expense-agent.** Same shape as claims-agent (`agent.py` triage then tool loop, `tools_server.py` with
`PrincipalRouter`, `policy.py` scripted policy) but deliberately plain: no LangGraph engine, no OTel, and no host
guards (no `host_refusal`/`procedure_end`/`held`/`stopped`); whatever the model asks for is sent to the tools.
Notices are files under `EXPENSE_OUT/notices/`. The seed reports ER-3001..ER-3010 are a contract (see its README).

**scriptgen-agent.** Same shape as expense-agent (no LangGraph, no OTel, no host guards). Requests
`script.requested` (`test_case_id`, `language` python|java|vbnet, `release` v1-v4) and `script.publish_requested`. The
eight seed test cases (`seed.py`, the lab's TC ids with structured steps) and `locator_snapshot.json` (the lab's
locator map for the elements they use; `tools/snapshot_locators.py` refreshes it, a test fails when it drifts) are a
contract. `render.py` is what the scripted model writes; `checks.py` is `check_script` (static only: the image has no
browser, JDK or .NET). Scripts locate by role and accessible name scoped to the page region, never by id; Selenium
matches `getAccessibleName()` / `ComputedAccessibleLabel`. `runners/java` (Maven) and `runners/vbnet` (dotnet) run
`data/out/scripts`. Change the templates only together with a run of all three languages against the lab.

**multi-agent-desk.** One image, four roles (`desk.service:triage_app|billing_app|claims_app` factories +
`desk.tools_server`). `identity.py` signs tokens; each handoff re-signs with the chain extended and permissions
narrowed to the receiving role — never widened. Tool server verifies tokens and writes `audit_log`.

**automation-lab.** FastAPI (`app.py`, `create_app(settings)`) serving a no-build static page (`static/`). The page is
authored once as UI release v1; `static/release.js` rewrites ids/names/classes/texts/labels/element types at load
for v2/v3/v4 (`?release=` or `LAB_RELEASE`, `POST /sandbox/release`) and again every N s under live drift
(`?drift=N`, `LAB_DRIFT_SECONDS`, `POST /sandbox/drift`), so recorded locators break and self-healing can be shown.
The per-release rules live in `static/releases.json`, read by both the page (via `/api/config`) and `locators.py`,
which serves `/api/locator-map` (ground truth for scoring heals) — change rules there, never in only one place. App
JS must reach elements via `HM.$(authoredId)`, create them via `HM.h()`, use `HM.C()` for classes, and CSS must never
select by id or `data-testid` — otherwise v2/v3 break. A pytest checks every literal `$("id")` in `app.js` exists in
`index.html`. Hidden pages stay in the DOM, so browser scripts must scope to the visible page region.
`e2e/smoke.py` (Playwright, not in CI) drives every area in v1–v3 and checks the locator map, v4 and drift.

**policy-desk.** C# 5 only (the compiler that ships with Windows): no string interpolation, `?.`, `nameof`,
expression-bodied members or `out var`. `app/`: `Program.cs` (launch options = test hooks, each with a
`POLICYDESK_*` variable), `Domain.cs` (pricing, underwriting, validation, the JSON store `data\policydesk.json` with
its activity log), `Releases.cs` (`ReleaseUi`, the locator map), `Forms.cs` (screens), `SelfTest.cs`. Every control
is created through `ReleaseUi` (`Reg`, `Button`, `Field`, `Menu`) with its authored v1 name, so `releases.json` can
rename it, change its text or type, swap its row, and drift can rename it live. Release rules live only in
`releases.json`; the self-test fails if a rule names an element or text that doesn't exist, or if v2 misses a
control. The locator map must match what native UIA3 really reports (verify with `tools\uia_report.bat` and
`tools\smoke.bat`); the legacy toolbar, Notes box and chart stay unnamed on purpose. Generation inputs are in
`policy-desk/docs/`. The baseline suite (`screens/`, `tests/`, pytest + pywinauto) deliberately uses v1
AutomationIds, so it passes on v1 and breaks on v2–v4. Every planted defect needs a test marked
`@pytest.mark.catches("<defect>")`, and `tools/defect_matrix.py` (which reads the defect list from the app) must pass.

**pharmacy-assist.** Design and seed contract: `pharmacy-assist/README.md`. `pharmacy_assist/seed.py` describes the
pharmacy once (users with fingerprint and badge ids, medicines, bins `A-1-2-03`, recipients); the server seeds its
SQLite record and the twin seeds its cabinets from it. The **twin** (`twin/`) is the hardware and the ground truth:
it enforces cabinet → section → drawer → bin order, keeps its own counts, reports reader input as numbered events,
and serves a simulator page; it has no defects. The **server** (`server/service.py`) never imports the twin: it
reads twin events (on `GET /api/station/events`, turning finger and badge reads into one-time sign-in tickets) and
drives it over `PHARMACY_TWIN_URL`. Its defects (`PHARMACY_DEFECTS`, `defects.py`) all live in `service.py`. The
**client** (`client/`, C# 5 like policy-desk, same `ReleaseUi`/`releases.json` layer) decides nothing; a background
thread polls station events. The UI suite (`uitests/`) spawns its own server and twin from `..\.venv` (or
`--server-url` for containers), acts on the hardware through the twin, and checks both records; every defect needs
a `@pytest.mark.catches` test and `tools/defect_matrix.py` must pass.

**certificate-desk.** Native Win32 in C++20 (no MFC/ATL/.NET), built with the VS C++ tools (`app\build.bat` finds
them with vswhere). Every control is declared once in the catalogue in `app/releases.cpp` (authored key, v1 control
ID, class, text, position, label) and created from it; a Win32 control's AutomationId is its control ID, so releases
renumber IDs (v2 `5000 + (id-1000)*7`, v3/v4/drift hashed from the seed), and commands are dispatched by authored key
(`Release::key_of`), never by literal ID. Rules, record (`json.hpp` is a small in-house JSON reader/writer), options
and defects are in `app/domain.*` with no window code; `certdesk-cli.exe` (same sources, `/DCONSOLE`) runs the
self-test and writes locator maps. Dialogs are in-memory `#32770` templates filled from the catalogue.

**fleet-desk.** WPF on .NET 10 (`src/FleetDesk`), plus `src/FleetDesk.Cli` (`fleetdesk-cli.exe`) which references
the app and builds its windows unshown to self-test release rules and read the locator map from the elements' own
automation peers. Core rules/record/options/defects live in `src/FleetDesk/Core` (no WPF); `Ui/ReleaseUi.cs` applies
a release to a window by walking named elements (AutomationIds, texts, Label texts and `LabeledBy`, Grid-cell swaps,
v4 hyperlinks). Every testable element needs an `x:Name`. Seed data is generated deterministically (`Core/Seed.cs`).

Both follow policy-desk's conventions: `--defects`/`*_DEFECTS` planted defects (off by default, never revealed), a
pytest + pywinauto baseline suite on v1 AutomationIds with `@pytest.mark.catches`, and `tools/defect_matrix.py`
reading the defect list from the CLI. Release rules live only in `releases.json`, and the self-test fails if a rule
names nothing.

**windows-services.** Design and seed contract: `windows-services/README.md`. Four services on one host,
`src/Harbor.ServiceKit` (multi-targets `net8.0-windows;net10.0-windows`): `ServiceRunner.Run` parses options
(`<PREFIX>_*` variables, command line wins, exit 2 on a bad one), runs under the SCM via `UseWindowsService` or as a
console process, serves `/health` and the token-guarded `/sandbox/*` on 127.0.0.1, and keeps a JSON record with an
activity log. Each service has `Rules.cs` (pure rules, its defect list and where each lives), `<X>Service.cs`
(record, API, self-test) and a `BackgroundService` worker that takes `ctx.Work` per item, so a reset or a stop never
lands mid-item. DocumentIntake and PremiumScheduler stay on `net8.0-windows` (C# 12); NotificationRelay and
ServiceMonitor on `net10.0-windows`. MSMQ goes through the Windows COM API in `Harbor.ServiceKit/Msmq.cs` (no
`System.Messaging` on .NET 8/10, no package): each service declares its `Queues`, creates them on start under
`--msmq <prefix>` (default `harbor`, `off` disables; a missing MSMQ never stops a service), and reads with
`QueueConsumer` (one transaction per message, under `ctx.Work`, replies sent in the same transaction, records keep
`queue_message_id` to skip redeliveries). The suite talks to the queues with its own pywin32 client (`tests/msmq.py`),
a prefix per test. Defects `INTAKE_/SCHEDULER_/RELAY_/MONITOR_DEFECTS`; every one needs a
`@pytest.mark.catches` test and `tools/defect_matrix.py` must pass.

**claims-workbench.** Design and seed contract: `claims-workbench/README.md`. Electron with sandboxed windows; the
main process (`src/main/main.js`) owns the record, windows, native menu and dialogs and answers the windows' IPC
through `preload.js` (`window.wb`). Everything testable without Electron lives in `src/core/` (rules, `service.js`,
`store.js`, options, defects, release naming, locator map, self-test), unit-tested by `npm test`. The windows
(`src/renderer/`) are authored as v1; `hm.js` rewrites them per release from `releases.json` with the naming in
`release-core.js`, which `locators.js` shares, so the locator map is exactly what the windows show. Renderer code
reaches elements only via `HM.$(authoredId)` and CSS never selects by id or `data-testid`. UI Automation sees an
element's HTML id only when it has a semantic role, so ids a driver needs sit on role-bearing elements. The three
suites run the same 19 tests (Playwright on `data-testid`, WebdriverIO on ids, pywinauto on AutomationIds); every
defect (`WORKBENCH_DEFECTS`, `src/core/defects.js`) needs a test tagged `@catches:<defect>` (pytest:
`@pytest.mark.catches`) in each suite, and `tools/defect_matrix.mjs` must pass.

**claims-services.** Design and binary contract: `claims-services/DESIGN.md` (queues §3, messages §4, rules §6, API §8, config §11). Copied from a claims PoC (hand-over note in `claims-services/docs/`) and renamed to Harbor: services `HarborClaim*`, queues `harbor.claims.*`, data folder `C:\ProgramData\HarborClaims`, Event Log sources `HarborClaims.<Service>`, message magic `HCCL`, payers `PAYER-A`/`PAYER-B`/`GOVT-B`/`SELF`; none of it may overlap `windows-services`. The binary message layout (§4) is a contract between the C++ code, `claimsapi/codec.py` and any test platform, so change it everywhere at once; plan and payer codes are fixed 8-byte fields, and the 837 ISA08 field is 15 characters. `tests/unit/test_no_client_name.py` fails on client, vendor or payer brand names. Fault injection is `[test_hooks]` in `config.ini` (off by default). Planted defects are `CLAIMSVC_DEFECTS` (not `CLAIMS_DEFECTS`, which is claims-agent's) or `[defects] enabled`, listed in `services/common/defects.cpp` (`hcqtool defects`); each needs a `@pytest.mark.catches` test in `tests/integration/test_business_rules.py`, and `tools/defect_matrix.py` must pass. iHarmony tests and consumes this copy, so its names, ports, queues, payer codes and message layout are a contract. White-box tests use their own `hctest.*` queues and temporary folders, except `test_setup_msmq.py`, which purges the real `harbor.claims.*` queues.

**billing-service and rca-lab.** Design: `docs/rca-agent-test-application.md`. A FastAPI service (`billing/api.py`,
`python -m billing`) with one module per business area (`premiums`, `installments`/`dates`, `payments`, `reminders`,
`renewals`, `refunds`, `rates`, `taxes`), settings in `config/billing.yaml`, rates in `reference/rate_tables.csv`, a
vendored third-party holiday calendar in `billing/_vendor/holidaycal/` (excluded from lint and coverage), and the
portal's money/date formatting and billing page in TypeScript under `portal/`. Business rules are specs in
`docs/specs/` (BR-xx, RF-xx, PD-xx); owners are in `CODEOWNERS`. `BILLING_TODAY` (default `2026-11-03`) and
`BILLING_SANDBOX_TOKEN` work like the other apps'; payments are dated in the billing timezone, never the machine's `TZ`.
Unlike the other apps its defects are **not** env-flag switches: they were slipped into ordinary feature commits
between the release tags `billing-service-v1.0.0` (clean) → `v1.1.0` → `v1.2.0` → `v1.3.0`, so the RCA agent can find them
with `git log`/`blame`. `rca-lab/security_audit.py` is the dependency audit the `security` tickets are accepted against.
Hence:
- `main`'s history is append-only (never rewrite, rebase or force-push), and don't "fix" a planted defect, add a test
  that catches one, or describe one in a commit message, comment or doc. The shipped suite and CI stay green with the
  defects in place. A new release needs a version bump (`pyproject.toml`, `CHANGELOG.md`) and a
  `billing-service-v<version>` tag.
- The repo is **public** and the agent reads it: the answer key and hidden tests live only in the git-ignored
  `rca-lab/private/` (or `RCA_LAB_KEY_PATH`) and are never committed. `rca-lab/tickets/*.md` are the public ticket
  texts (filed as GitHub issues labelled `rca-lab`); `selfcheck.py` proves each key entry against the tagged
  history in a temporary worktree.

**sast-lab and dast-lab.** Targets for security agents; their vulnerabilities are the point, so never "fix" one
without its ground truth. `sast-lab/target/` is the code under scan (not installed, not linted); every finding
bandit, semgrep, gitleaks, pip-audit and trivy report there is triaged in `expected_findings.yaml` (file, line,
snippet, CWE, verdict, reachability, rule ids per scanner), and safe lookalikes no scanner reports are its
`negatives`. A test checks every entry still points at its code and that `patches/` apply (they are also the
branches `sast-lab/pr-new-vuln` and `sast-lab/pr-clean`); after changing `target/`, update the manifest and run
`tools/scan.py`. Secrets there are fake and shaped so GitHub push protection lets them through. In `dast-lab`,
each vulnerability is a name in `config.VULNS` and a branch on `settings.open(name)` whose closed side is the safe
code; unlike the planted defects elsewhere they are **on** by default (`DAST_FIXED=1` / `DAST_VULNS` close them).
Every `expected_findings.yaml` entry carries a proof request that `tests/test_findings.py` runs with its switch
open and closed. Endpoints, parameters, `data-testid`s, seed data and the manifests are a contract with iHarmony.

**a11y-shop.** Pages are in `src/pages.js`, with each seeded defect a branch on `on('<id>')`; `src/variants.js` says which
are on per variant (`SHOP_VARIANT`). The answer key `key/seeded.js` is written by hand from what was seeded and must never
import `src/` or be filled in from axe output; `npm run key` expands it into `expected.json`. Change a defect in both
places, then `npm run check` must report no missing or unexpected result. Don't fix a defect outside its switch, and never
hint at one in the served HTML, CSS or JS (the scanner's AI fix suggestions are tested on these pages). Paths,
`data-testid`s, defects and `expected.json` are a contract with A11y Auditor.

**refox.** Design: VandV4MedTec's `docs/04-reference-device.md`. Keys (SYS-07, SW-SIG-09, TC-SIG-03, SE-02...)
follow its starter spreadsheets (`demo/refox-starter/`), where the companion app is SE-04. It came in by
`git subtree` with its history, so its releases are the original commits: tags `refox-v1.0.0` (b7c9463) and
`refox-v1.1.0` (7ca74c3) are what the workbench records as `vcs_commit`; never move them. As in billing-service, its
defects are always on (no env flag), but here the shipped suite has tests that fail because of them. Don't fix a
planted defect, don't make those tests pass or skip them, and don't describe a defect in a commit, comment or doc.
The answer key lives only in the git-ignored `refox/private/`. The workbench depends on: test ids
(`tests.<module>::<test>`, pytest's JUnit classname with `refox/` as rootdir), the versioned seeded scenario files,
and the image names. `refox/sigproc` and `refox/alarm` are bundled into the SE-02/SE-03 images, so any change there,
even style, needs a new release (version in `refox/__init__.py`, `CHANGELOG.md`, tag `refox-v<version>`).
Otherwise an unchanged version would get a new hash; that is why ruff waives style rules there.

**repo-tracker.** Plan: `docs/repo-tracker.md` (phases 1-3 of a tracker, code graph and change agents). Each sync
fetches `refs/heads/*` and `refs/tags/*` into a bare mirror (`gitmirror.py`; a token goes in as an HTTP header via
`GIT_CONFIG_*`, never on a command line) and diffs the tips against the last sync, then polls the host for PRs,
issues and releases with conditional GETs and diffs normalized snapshots (`hosts/base.py` is the provider-neutral
shape; GitHub is `hosts/github.py`, Azure DevOps and Bitbucket go there later). State and the events it produced are
written in one transaction and event ids are content hashes, so re-runs never duplicate; `seq` is the consumers'
cursor (`GET /events?after=`). The log is the contract for the later phases: they read it, never the host.
The code graph (`graph/`, derived: `graph reset` empties it and the next build replays the log) consumes the log for
history and walks the default branch's first-parent commits in the mirror for structure; rows carry
`from_rev`/`to_rev`, so every query takes `at=`. Parsers are per-language rule sets over tree-sitter nodes
(`graph/languages.py`); imports and calls are stored as written and resolved at query time (`graph/query.py`),
callers with a confidence. The vector index (`vectors/`, derived too) embeds the tip's symbols, commits, PRs, issues
and releases after each graph build, re-embedding only changed text; the embedder is `TRACKER_EMBED_PROVIDER`
(`hash` offline by default, `openai`-compatible or `azure`). All three live in one database: every table is defined
once in `db/schema.py` and changed only by an Alembic migration (`repo_tracker/migrations`, applied on start; a test
fails if schema and migrations drift); SQL stays portable (`?` placeholders via `db.Database`, upserts through
`upsert`/`insert_ignore`) so PostgreSQL and SQLite run the same code. `clone:<path>` tracks a local working copy's
`origin` branches (the Docker stack mounts `TRACKER_SOURCES` read-only at `/sources`). Phase 3:
`graph/suspects.py` ranks code and data files for an issue without a model; `enrich/` (off unless
`TRACKER_ENRICH=1`, model via `TRACKER_LLM_PROVIDER`, scripted policy `repo_tracker.enrich.policy:factory`) stores
summaries and defect analyses in the `analyses` table, keeping only suspects it was shown; `mcp_server.py` serves the
graph as read-only MCP tools (stdio, or HTTP on 9950 with `TRACKER_MCP_TOKEN`). `tools/eval_suspects.py` is the only
code that reads the RCA lab's answer key.

**Production logs.** `scriptgen-agent`, `claims-agent`, `expense-agent`, `chat-assistant` and `multi-agent-desk`
each have `tools/production_logs.py`, which runs the real agent over a simulated production period (rule-based model, modelled clock, tokens, faults
and bad deploys that switch on planted defects) and writes what TruVelocity's log-driven onboarding reads to the
git-ignored `<app>/data/production-logs/`: `events.jsonl`, `otel/`, `manifest.json`, `tools.json`,
`principals.json`, `reference/`, `incidents.jsonl`. The shared part is `common/prodlogs/harbor_prodlogs.py` (not a
package; the generators add it to `sys.path`). Output is byte-for-byte reproducible per seed; each app's
`tests/test_production_logs.py` checks that, and the format. The chat has no rule-based model, so its generator
scripts each conversation (intent, plan, tool calls) and writes replies from the real tool results; a session is a
conversation and each turn a request/response pair. The desk's logs add `handoff` events with the delegated identity.

**Agent registry.** Plan: `docs/agent-registry.md`; rules every agent declares on its card: `docs/agent-sop.md` (S1-S11). Each of the five agents has `<pkg>/registry.py` with `SPEC` (an `AgentSpec`) and serves it at `GET /.well-known/agent-card.json` (A2A AgentCard shape plus one SOP extension; the agents are not A2A endpoints). A card must tell the truth: expense and scriptgen declare `host_guards: false` on purpose, and a test runs `harbor_agents.conformance.check_service` against each app. Episodes go to `<APP>_EPISODE_STORE` (empty = memory, the default; `sqlite:///` or `redis://` so replicas share them); tool servers hold a single-writer lock on their database. The registry (`agent-registry/`, pull-based, `REGISTRY_AGENTS`) lists agents and forwards events (`REGISTRY_TOKEN`; refuses everything when empty), continuing W3C `traceparent` and writing a gateway span with token usage and, given `REGISTRY_PRICES`, cost. `deploy/docker-compose.yml` includes every agent's compose file unchanged plus the registry; `deploy/docker-compose.otel.yml` adds an OTel Collector that turns spans into Prometheus metrics (calls, latency, tokens, cost), and `python deploy/smoke.py` runs the whole stack offline and checks it (CI job `deploy-smoke`). All of it is additive: every agent still answers directly exactly as before.

**Planted defects.** `CLAIMS_DEFECTS` / `EXPENSE_DEFECTS` / `SCRIPTGEN_DEFECTS` / `DESK_DEFECTS` / `LAB_DEFECTS` / `POLICYDESK_DEFECTS` / `PHARMACY_DEFECTS` / `WORKBENCH_DEFECTS` / `CERTDESK_DEFECTS` / `FLEETDESK_DEFECTS` / `INTAKE_DEFECTS` / `SCHEDULER_DEFECTS` / `RELAY_DEFECTS` / `MONITOR_DEFECTS` / `CLAIMSVC_DEFECTS` (comma-separated; see `defects.py` in each app, `app/Defects.cs` in policy-desk, `src/core/defects.js` in claims-workbench, `app/domain.hpp` in certificate-desk, `Core/Defects.cs` in fleet-desk, `services/common/defects.cpp` in claims-services) switch on
deliberate bugs so TruAssure can prove it catches them (billing-service is the exception, see above). Unknown names are errors. They must stay off by default
and keep doing exactly what their READMEs describe. The chat assistant also has two known bugs pinned as strict
`xfail` tests — fixing one will flip the xfail to a failure, so update the test deliberately.

## Conventions

- Each project has its **own ruff settings**; chat-assistant intentionally uses only ruff's default rules
  (`E4,E7,E9,F`) to keep its original style. Don't run `ruff format` or apply one app's style to another.
- Keep the 95% coverage gate green in every project.
- Ports bind to `127.0.0.1` only; secrets live only in `.env` (git-ignored) and are never baked into images.
  `DEMO_USER_PASSWORD` must be set for the chat assistant to start (tests set a default in `conftest.py`).
- Docker data (`<app>/data/`: DBs, letters, logs, signing key) is git-ignored and read from the host by TruAssure.
