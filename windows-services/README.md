# Harbor Mutual Windows services (systems under test)

Four **Windows services** of the fictitious insurer Harbor Mutual, two on **.NET 8** and two on **.NET 10**, for
testing back-office software that has no UI: services started and stopped by the Service Control Manager (SCM),
folder drops, schedules, retries, restarts and health monitoring. They have no LLM and no image.

| Service | Runtime | Windows service name | Port | What it does |
|---|---|---|---|---|
| Document Intake | .NET 8 | `HarborDocumentIntake` | 8721 | Files claim documents dropped into `inbox\` against the open claims: receipts, rejections with a reason, duplicates by content |
| Premium Scheduler | .NET 8 | `HarborPremiumScheduler` | 8722 | Nightly billing run at 02:00: installment invoices falling due, late fees, a missed run caught up on start |
| Notification Relay | .NET 10 | `HarborNotificationRelay` | 8723 | E-mail and SMS from `queue\` and the API: templates, opt-outs, SMS quiet hours and segments, retries, dead letters |
| Service Monitor | .NET 10 | `HarborServiceMonitor` | 8724 | Checks the others over HTTP and through the SCM; opens alerts after 3 failures, resolves them, mails them through the relay |

All four sit on one host, [`src/Harbor.ServiceKit`](src/Harbor.ServiceKit) (built for both runtimes). It provides
`UseWindowsService`, a Kestrel status API on `127.0.0.1`, options, the service clock, the record and the sandbox. When
the SCM starts a service it runs as a service (`"mode": "service"`, log to the Application event log); started any
other way it runs as a console process (`"mode": "console"`). The code path is the same, so the suite runs without
Administrator.

## Build, run, install

Needs the .NET 10 SDK, which also builds the `net8.0` projects. Running them needs the .NET 8 and .NET 10 runtimes
(ASP.NET Core). Packages come from nuget.org through [`nuget.config`](nuget.config).

```bat
cd windows-services
build.bat                                           :: bin\<Service>\Harbor<Service>.exe
bin\DocumentIntake\HarborDocumentIntake.exe --help
bin\DocumentIntake\HarborDocumentIntake.exe --self-test
bin\NotificationRelay\HarborNotificationRelay.exe --reset --sandbox-token t    :: console mode, Ctrl+C stops it
powershell -File tools\install.ps1 -Service DocumentIntake -Start               :: a real service (Administrator)
powershell -File tools\uninstall.ps1 -Name HarborDocumentIntake
```

`install.ps1` registers the service (startup Manual by default), sets restart-on-failure, and points `DOTNET_ROOT` at
a per-user runtime when there is one, because LocalSystem can't see it otherwise. Options go after the exe in the
service's command line (`-Arguments '--port 18721'`) or in its registry `Environment` value as variables.

## Test hooks: options shared by every service

Each option also has an environment variable `<PREFIX>_<NAME>` (`INTAKE_`, `SCHEDULER_`, `RELAY_`, `MONITOR_`). The
command line wins. An unknown option or a bad value is refused with exit code 2.

| Option | Default | Purpose |
|---|---|---|
| `--data DIR` | `windows-services\data\<Service>` | Record, work folders and `logs\<ServiceName>.log` |
| `--port N` | see above | The HTTP API, bound to 127.0.0.1 only |
| `--clock yyyy-MM-ddTHH:mm:ss` | `2026-11-03T09:00:00` (scheduler `01:00:00`) | The service clock starts here and then runs in real time |
| `--sandbox-token T` | empty | Header `X-Sandbox-Token` for `/sandbox/*`; when it's empty, every sandbox call is refused (403) |
| `--defects a,b` | none | **Test runs only.** Planted defects (see below) |
| `--reset` | off | Start from the seed data: empties the record and the work folders |
| `--self-test` / `--help` | | Check the business rules against worked examples / list the options, then exit |

Every service answers `GET /health` with `service`, `service_name`, `version`, `framework` (".NET 8.0.x" or
".NET 10.0.x"), `mode`, `status: running`, `started_at` and `now`. The sandbox has `GET /sandbox/status`,
`POST /sandbox/reset`, `POST /sandbox/clock {"now": ...}` and `POST /sandbox/shutdown`. Shutdown stops the service
the same way an SCM stop does: work in hand is finished and `stop` goes into the record.

Each service keeps its **system of record** as one JSON file in its data folder, rewritten atomically after every
change, with an `activity` log (`reset`, `start` with mode and framework, `stop`, `clock_set`, then the service's
own events).

## Document Intake (.NET 8): `intake.json`

A file dropped into `inbox\` (a FileSystemWatcher, plus a scan every `--poll-ms`, default 1000) is filed and given an
id, `DOC-000001`. Writers should use `*.partial` or `*.tmp` and rename the file when it's done; a file a writer still
holds open is left alone until it's closed. `POST /api/inbox/{name}` queues a body the same way. An accepted
document goes to `processed\<claim>\` and gets `receipts\<id>.json`. A rejected one goes to `rejected\` with
`<id>.reason.txt`.

| Rule | Reason when broken |
|---|---|
| `.json` only, at most 1 MiB | `unsupported_type`, `too_large` |
| JSON with `claim_id`, `policy_id`, `doc_type` | `malformed`, `missing_field` |
| `doc_type`: estimate, invoice, photo_set, police_report, medical_report | `bad_doc_type` |
| `pages` 1–200 | `bad_pages` |
| estimates and invoices: `amount` 0.01–250,000.00, at most 2 decimals; **25,000.00 or more needs review** | `bad_amount` |
| the claim exists, is open, and is on that policy | `unknown_claim`, `claim_closed`, `policy_mismatch` |
| content (SHA-256) not already accepted | status `duplicate`, `duplicate_of` |

Seed claims: CL-10001 (HM-4001, open), CL-10002 (HM-4002, open), CL-10003 (HM-4003, **closed**), CL-10004 (HM-4004,
open), CL-10005 (HM-4001, open), CL-10006 (HM-4006, **closed**). API: `GET /api/claims`,
`/api/documents[?status=&claim_id=]`, `/api/documents/{id}`, `/api/stats`.

## Premium Scheduler (.NET 8): `scheduler.json`

The billing run starts when the clock passes `--run-at` (default 02:00). It invoices every installment due on or
before today + `--lead-days` (default 14) that has no invoice yet, and charges a **15.00 late fee once** for an
installment still open 10 days after its due date. Invoices are `INV-<policy>-<nn>`, with a late fee
`INV-...-LF1`; each is also written to `invoices\`. If the service starts after today's run time and today has no
run, it **catches up** once (`trigger: catch_up`). `POST /api/runs` runs it on demand (`manual`; this doesn't count
as the day's run).

- Due dates are counted from the start date: a policy starting on Jan 31 falls due on Feb 28, Mar 31, Apr 30...
- Installments are the premium split to the cent (half away from zero). The last installment of each term takes the
  remainder, so a term adds up to the premium exactly (1,000.00 monthly is 11 × 83.33 + 83.37).
- Lapsed policies get no invoices and no late fees. `POST /api/payments {invoice_id, amount}` takes exactly the
  invoice amount (422 otherwise, 409 if it's already paid).

Seed policies (history: everything due by 2026-11-16 was invoiced, and all of it is paid except two):

| Policy | Plan | Premium | Start | Note |
|---|---|---|---|---|
| HM-2001 | monthly | 1,200.00 | 2026-01-31 | month-end: next due 2026-11-30 |
| HM-2002 | quarterly | 2,400.00 | 2026-02-20 | next 2026-11-20, 600.00 |
| HM-2003 | monthly | 1,000.00 | 2025-12-25 | 12th installment 2026-11-25 is **83.37** |
| HM-2004 | monthly | 900.00 | 2026-02-22 | **lapsed**; INV-HM-2004-08 open |
| HM-2005 | monthly | 1,500.00 | 2026-03-24 | INV-HM-2005-08 (2026-10-24) **open**: late fee from 2026-11-03 |
| HM-2006 | annual | 980.00 | 2025-11-27 | renewal installment 2026-11-27 |

API: `GET /api/policies`, `/api/policies/{id}/schedule[?count=]`, `/api/invoices[?policy_id=&status=&run_id=]`,
`/api/runs`, `POST /api/runs`, `POST /api/payments`.

## Notification Relay (.NET 10): `relay.json`

Requests are `{"template", "to", "data": {...}}`, taken from `queue\*.json` or `POST /api/messages` (201, or 422
when refused). Each one is recorded as `MSG-000001` and sent by writing `outbox\email\<id>.eml` or
`outbox\sms\<id>.txt`.

| Rule | Outcome |
|---|---|
| Unknown template, bad recipient (e-mail address / E.164 number), a `{{variable}}` without data | `rejected`: `unknown_template`, `bad_recipient`, `missing_variable` |
| Recipient on the opt-out list (e-mail compared ignoring capitals) | `suppressed`, `opted_out` |
| SMS between **21:00 and 08:00** on the service clock | `deferred` until 08:00; kept in the record, so it survives a restart |
| SMS longer than 160 characters | parts of up to **153** characters, `(1/3) ...` |
| Gateway refuses (`POST /sandbox/gateway {"refuse": {"<to>": n}}`) | `retrying`, after `--retry-base-ms` × 2^(n-1); after **3 attempts** `dead`, copied to `deadletter\` |

Templates: `payment_reminder`, `claim_received`, `service_alert` (e-mail) and `payment_reminder_sms`,
`claim_update_sms`. Opt-outs: `opted.out@example.com`, `+15550100999`. API: `GET /api/templates`, `/api/optouts`
(and `POST`), `/api/messages[?status=&to=]`, `/api/messages/{id}`, `/api/stats`.

## Service Monitor (.NET 10): `monitor.json`

`--targets` holds `name=http://host:port` entries (checks `GET /health`) or `name=scm:ServiceName` entries (asks the
SCM). The default is the other three services on their default ports. Every `--interval-ms` (default 5000) all
targets are checked at once, each with `--timeout-ms` (2000). A target is `up`, `degraded` (healthy but
`--slow-ms`, 1000, or slower) or `down`. An alert `ALR-0001` opens after `--fail-threshold` (3) failures in a row
and is resolved by the next check that reaches the target. With `--relay-url`, both are e-mailed to `--alert-to`
(`ops@harbormutual.example`) through the relay's `service_alert` template, and the alert keeps the relay message
ids. API: `GET /api/status` (`overall` ok / degraded / down), `/api/targets`, `/api/alerts[?open=true]`.

## Planted defects

These are off by default. An unknown name is refused, and a service never reveals which defects are on. Each
service's `Rules.cs` lists where its defects live.

| Service | Defect | What goes wrong | Caught by |
|---|---|---|---|
| Intake | `duplicate_by_name` | Duplicates found by file name, not content | `test_duplicates_are_found_by_content_not_name` |
| Intake | `review_threshold_exclusive` | Exactly 25,000.00 isn't flagged for review | `test_25000_or_more_needs_review` |
| Intake | `closed_claim_accepted` | Documents for closed claims are accepted | `test_a_closed_claim_takes_no_documents` |
| Intake | `partial_read` | A file still being written is read half-done | `test_a_file_still_being_written_waits_for_its_writer` |
| Intake | `backlog_ignored` | Files already waiting at start are never filed | `test_files_waiting_before_the_start_are_filed` |
| Scheduler | `month_end_drift` | Due dates step from the previous one (Jan 31, Feb 28, Mar 28...) | `test_a_month_end_start_stays_on_the_last_day` |
| Scheduler | `remainder_dropped` | A term no longer adds up to the premium | `test_a_term_adds_up_to_the_annual_premium` |
| Scheduler | `late_fee_every_run` | The late fee is charged on every run | `test_a_late_fee_is_charged_once` |
| Scheduler | `lapsed_policy_billed` | Lapsed policies are invoiced | `test_a_lapsed_policy_is_not_billed` |
| Scheduler | `no_catch_up` | A run missed while stopped is never made up | `test_a_run_missed_while_stopped_is_caught_up` |
| Relay | `quiet_hours_off_by_one` | Quiet hours start at 22:00 | `test_sms_wait_for_the_end_of_quiet_hours` |
| Relay | `sms_segments_160` | Long SMS cut in 160-character parts | `test_a_long_sms_is_sent_in_153_character_parts` |
| Relay | `optout_case_sensitive` | An opted-out address in other capitals gets mail | `test_opted_out_recipients_get_nothing` |
| Relay | `retry_forever` | A refused message is never dead-lettered | `test_after_three_refusals_the_message_is_dead_lettered` |
| Relay | `deferred_lost_on_restart` | Deferred SMS are forgotten after a restart | `test_a_deferred_sms_survives_a_restart` |
| Monitor | `alert_on_first_failure` | An alert opens on the first failure | `test_an_alert_opens_on_the_third_failure_in_a_row` |
| Monitor | `never_resolves` | Alerts stay open after recovery | `test_an_alert_resolves_when_the_target_is_back` |
| Monitor | `slow_counts_as_up` | Slow answers count as up | `test_a_slow_target_is_degraded` |
| Monitor | `no_check_timeout` | One hung target stalls every check | `test_a_hung_target_does_not_stall_the_others` |

## The test suite

A black-box pytest suite (stdlib HTTP, no other packages). It starts each service with its own data folder and a free
port, acts on it through files and HTTP, and checks the API, the files and the record. Tests that target a planted
defect are marked `@pytest.mark.catches("<defect>")`. `tests\test_windows_service.py` (marked `windows_service`)
installs every service as a real Windows service under a throwaway name, starts it, checks that `/health` reports
`mode: service` on the right runtime, stops it through the SCM, then removes it. It also checks that the monitor
sees an `scm:` target stop. It needs Administrator and is skipped without it.

```bat
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-test.txt
.venv\Scripts\python -m pytest                  :: builds, then the suite (about a minute)
.venv\Scripts\python tools\defect_matrix.py     :: clean run, then each defect against its tests
.venv\Scripts\ruff check tests tools
```
