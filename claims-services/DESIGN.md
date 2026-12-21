# Harbor Mutual Claims Services – Design

**Claims Processing Pipeline: C++ Windows Services + MSMQ + SQLite + FastAPI + Angular 20**

| | |
|---|---|
| **Status** | Design – ready to build |
| **Last updated** | 2026-11-13 |

---

## Table of Contents

1. [Purpose & Scope](#1-purpose--scope)
2. [System Overview](#2-system-overview)
3. [MSMQ Queues](#3-msmq-queues)
4. [Message Formats (Binary Contracts)](#4-message-formats-binary-contracts)
5. [Database (SQLite)](#5-database-sqlite)
6. [Windows Services – Detailed Behavior](#6-windows-services--detailed-behavior)
7. [Processing Guarantees, Transactions & Failure Handling](#7-processing-guarantees-transactions--failure-handling)
8. [Monitoring API (FastAPI)](#8-monitoring-api-fastapi)
9. [Angular 20 UI – What the User Sees](#9-angular-20-ui--what-the-user-sees)
10. [Worked Examples (End-to-End Data Flows)](#10-worked-examples-end-to-end-data-flows)
11. [Configuration, Logging & Deployment](#11-configuration-logging--deployment)
12. [Test Hooks – What Black-Box Tests Can Check](#12-test-hooks--what-black-box-tests-can-check)
13. [Repository Layout](#13-repository-layout)
14. [Implementation Plan & Build Order](#14-implementation-plan--build-order)
15. [Containerized Deployment (Windows Containers)](#15-containerized-deployment-windows-containers)

---

## 1. Purpose & Scope

This folder holds a **realistic stand-in for an insurer's legacy claims platform** (the fictitious Harbor Mutual), a system under test for black-box test platforms.

| Component | Technology | Role |
|---|---|---|
| 3 × Windows Services (4 from step 13: file ingest, §6.4) | C++20, Win32 SCM, MSMQ C API (`mq.h`/`mqrt.lib`), SQLite C library | Business processing (the "legacy" core) |
| Messaging | MSMQ private **transactional** queues | Communication between the services |
| Database | SQLite 3 (WAL mode) | Persistent state shared by the services |
| Monitoring API | Python 3.12, FastAPI, pywin32 | Read-only view of services, queues and DB for the UI; optional demo claim submit |
| UI | Angular 20 (standalone components, signals, Angular Material) | Shows what the services are doing |

**Black-box rule:** a test platform never imports this code. It talks to the system only through MSMQ, the SQLite file, the Windows Service Control Manager, the Event Log, log files, the API and the UI. The white-box tests that ship with it (`services/tests`, `api/tests`, `tests/`) are the exception.

---

## 2. System Overview

```
                    ┌──────────────────────────────────────────────────────────────────────┐
  External         │                         APPLICATION UNDER TEST                        │
  submitters       │                                                                        │
  (tests,          │   harbor.claims.intake        harbor.claims.validate        harbor.claims.adjudicate        │
   API POST)  ───► │  ═══════════════►[1]═══════════════►[2]═══════════════►[3]             │
                   │                 Intake             Validator           Adjudicator      │
                   │                   │  │               │  │  │            │  │           │
                   │                   │  │ errors        │  │  │ rejects    │  │ results   │
                   │                   │  └──────────┐    │  │  └─────────┐  │  └────────┐  │
                   │                   │             ▼    │  ▼            ▼  │           ▼  │
                   │                   │      harbor.claims.error◄──┘     harbor.claims.result ◄────────┘  │
                   │                   ▼                 ▼                  ▼               │
                   │            ┌─────────────────────────────────────────────────┐        │
                   │            │        SQLite  C:\ProgramData\HarborClaims\      │        │
                   │            │        claims.db  (WAL)                           │        │
                   │            └─────────────────────────────────────────────────┘        │
                   │                                  ▲            ▲ queue depths / SCM     │
                   │                                  │ read       │                       │
                   │                          ┌───────┴────────────┴──┐    HTTP/JSON        │
                   │                          │   FastAPI (port 8740)  │◄───────────────┐   │
                   │                          └────────────────────────┘                │   │
                   │                                               ┌────────────────────┴┐  │
                   │                                               │ Angular 20 UI (4240) │  │
                   │                                               └──────────────────────┘  │
                   └──────────────────────────────────────────────────────────────────────┘
```

**Claim lifecycle (status in `claims.status`):**

```
           ┌──────────► REJECTED   (Validator: business rule failed)
           │
RECEIVED ──┴──► VALIDATED ──► ADJUDICATED   (Adjudicator: payment calculated)

ERROR   (any service: unrecoverable technical failure on a known claim after max retries)
```

Malformed messages (e.g. a bad envelope) never create a claim row. They go to `harbor.claims.error` and `error_log` only.

**File drop (step 13):** in front of `harbor.claims.intake` sits a fourth service, **ClaimFileIngestSvc** (§6.4). Submitters drop X12 837P files into `edi\inbox\`; the service checks each file and each claim in it, sends the good claims to `harbor.claims.intake` as `ClaimSubmit` messages, and files the original away with an acknowledgment:

```
EDI 837 file ─► edi\inbox\ ─► ClaimFileIngestSvc ─┬─► harbor.claims.intake ─► (pipeline above)
                                                  ├─► edi\archive\   + .ack.json  (≥ 1 claim sent)
                                                  └─► edi\rejected\  + .ack.json  (nothing sent)
```

---

## 3. MSMQ Queues

All queues are **local private transactional** queues. Path format: `.\private$\<name>`.

| Queue | Producer(s) | Consumer | Message type(s) | MSMQ Label |
|---|---|---|---|---|
| `harbor.claims.intake` | External: test tools, `POST /api/claims`, ClaimFileIngestSvc (§6.4) | **ClaimIntakeSvc** | `ClaimSubmit` (1) | `ClaimSubmit` |
| `harbor.claims.validate` | ClaimIntakeSvc | **ClaimValidatorSvc** | `ClaimReceived` (2) | `ClaimReceived` |
| `harbor.claims.adjudicate` | ClaimValidatorSvc | **ClaimAdjudicatorSvc** | `ClaimValidated` (3) | `ClaimValidated` |
| `harbor.claims.result` | ClaimValidatorSvc (rejects), ClaimAdjudicatorSvc | Downstream system (simulated: tests / UI "Outbox" view) | `ClaimResult` (4) | `ClaimResult:<STATUS>` |
| `harbor.claims.error` | All services | Operations (UI "Errors" view, tests) | Original raw bytes, unchanged | `ERR:<code>:<service>` |

**Message properties set on every send:**

| MSMQ property | Value |
|---|---|
| `PROPID_M_BODY` | Packed binary struct (see §4) |
| `PROPID_M_BODY_TYPE` | `VT_ARRAY \| VT_UI1` (`0x2011`, raw bytes). This is what the MSMQ COM API and .NET write for a byte array, and the only byte type COM's `MSMQMessage.Body` can read back. Verified in step 2: with `VT_UI1 \| VT_VECTOR` (`0x1011`) the bytes arrive intact, but reading `.Body` from Python fails with `E_INVALIDARG`. |
| `PROPID_M_LABEL` | As in the table above |
| `PROPID_M_CORRELATIONID` | 20 bytes = 16-byte GUID of the claim's correlation ID + 4 zero bytes; carried unchanged through every step |
| `PROPID_M_APPSPECIFIC` | `msg_type` (1–4), for quick filtering without parsing the body |
| `PROPID_M_TIME_TO_BE_RECEIVED` | **Not set** (MSMQ default `INFINITE`): a message the pipeline sends never expires, so a stage that is down only delays claims. An external producer may give its own `ClaimSubmit` a lifetime; if it runs out before Intake receives the message, MSMQ removes it (to the transactional dead-letter queue if the producer set `MQMSG_DEADLETTER`) and the claim never enters the pipeline: no row, no `error_log` entry. The lifetime is not carried over to the messages the services send |

The **queue depth** of each queue is shown in the UI and checked by black-box tests.

---

## 4. Message Formats (Binary Contracts)

All structs use `#pragma pack(push, 1)`. Encoding rules:

- Integers are little-endian.
- Strings are **fixed-width ASCII, null-padded**. A field that is exactly full has **no** terminator.
- Money is **integer cents** (`int64`). Percentages are **basis points** (`uint16`; 2000 = 20.00%).
- Dates are `char[8]` in `YYYYMMDD`. Timestamps are `int64` epoch milliseconds (UTC).

### 4.1 Common header – `MsgHeader` (56 bytes)

| Offset | Field | Type | Notes |
|---|---|---|---|
| 0 | `magic` | `uint32` | `0x4C434348` (ASCII `HCCL`) |
| 4 | `version` | `uint16` | `1` |
| 6 | `msg_type` | `uint16` | 1 = ClaimSubmit, 2 = ClaimReceived, 3 = ClaimValidated, 4 = ClaimResult |
| 8 | `body_length` | `uint32` | Bytes following the header |
| 12 | `correlation_id` | `char[36]` | GUID text, e.g. `3f2a…-…` |
| 48 | `created_utc` | `int64` | When this message was produced |

### 4.2 `ClaimSubmit` (type 1) and `ClaimReceived` (type 2) – body 85 bytes

`ClaimReceived` has the same layout as `ClaimSubmit`. ClaimIntakeSvc forwards a **normalized** copy: fields trimmed and upper-cased.

| Offset | Field | Type | Example |
|---|---|---|---|
| 0 | `claim_id` | `char[20]` | `CLM-000123` |
| 20 | `patient_id` | `char[16]` | `P-1001` |
| 36 | `provider_npi` | `char[10]` | `1234567893` |
| 46 | `payer_code` | `char[8]` | `PAYER-A` / `PAYER-B` / `GOVT-B` / `SELF` |
| 54 | `service_date` | `char[8]` | `20261105` |
| 62 | `cpt_code` | `char[5]` | `99213` |
| 67 | `icd10_code` | `char[8]` | `J06.9` |
| 75 | `units` | `uint16` | `1` |
| 77 | `billed_amount_cents` | `int64` | `15000` ($150.00) |

### 4.3 `ClaimValidated` (type 3) – body 103 bytes

The 85 bytes of `ClaimReceived` plus the enrichment ClaimValidatorSvc looks up from the database:

| Offset | Field | Type | Notes |
|---|---|---|---|
| 85 | `plan_code` | `char[8]` | Patient's plan, resolved from `patients` |
| 93 | `coinsurance_bps` | `uint16` | From `payer_plans` |
| 95 | `copay_cents` | `int64` | From `payer_plans` |

### 4.4 `ClaimResult` (type 4) – body 68 bytes

| Offset | Field | Type | Notes |
|---|---|---|---|
| 0 | `claim_id` | `char[20]` | |
| 20 | `status` | `char[12]` | `ADJUDICATED` / `REJECTED` |
| 32 | `reject_code` | `char[4]` | e.g. `V004`; empty if adjudicated |
| 36 | `allowed_cents` | `int64` | 0 if rejected |
| 44 | `paid_cents` | `int64` | 0 if rejected |
| 52 | `patient_resp_cents` | `int64` | 0 if rejected |
| 60 | `processed_utc` | `int64` | |

> A black-box test can mirror these structs with `ctypes.Structure` (`_pack_ = 1`) and build or parse messages byte for byte.

---

## 5. Database (SQLite)

- **File:** `C:\ProgramData\HarborClaims\claims.db`
- **Settings:** `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;`
- **Schema owner:** AUT (`db/schema.sql`, `db/seed.sql`). A setup script creates the database and loads reference data.

### 5.1 Reference data (seeded, read by the services)

| Table | Columns | Read by |
|---|---|---|
| `patients` | `patient_id` PK, `name`, `dob`, `payer_code`, `plan_code`, `coverage_start`, `coverage_end`, `deductible_remaining_cents` | Validator (read); Adjudicator (read **and update** deductible) |
| `providers` | `npi` PK, `name`, `active` (0/1) | Validator |
| `payer_plans` | `plan_code` PK, `payer_code`, `coinsurance_bps`, `copay_cents` | Validator |
| `fee_schedule` | (`payer_code`, `cpt_code`) PK, `allowed_amount_cents` | Validator (CPT exists?); Adjudicator (allowed amount) |

### 5.2 Transactional data (written by the services)

| Table | Columns | Written by |
|---|---|---|
| `claims` | `claim_id` PK, `correlation_id`, `patient_id`, `provider_npi`, `payer_code`, `plan_code`, `service_date`, `cpt_code`, `icd10_code`, `units`, `billed_amount_cents`, `status`, `reject_code`, `reject_reason`, `received_utc`, `validated_utc`, `adjudicated_utc`, `updated_utc` | Intake (INSERT); Validator and Adjudicator (UPDATE) |
| `adjudications` | `claim_id` PK/FK, `allowed_cents`, `copay_cents`, `deductible_cents`, `coinsurance_cents`, `paid_cents`, `patient_resp_cents`, `adjudicated_utc` | Adjudicator |
| `claim_events` | `id` PK, `claim_id`, `correlation_id`, `service`, `event_type`, `detail`, `event_utc` | All services (feeds the UI timeline) |
| `error_log` | `id` PK, `service`, `queue`, `msmq_message_id`, `error_code`, `detail`, `raw_body` BLOB, `created_utc` | All services |
| `message_attempts` | `msmq_message_id` PK, `service`, `attempts`, `last_error`, `updated_utc` | All services (poison-message tracking) |
| `service_heartbeats` | `service_name` PK, `pid`, `state`, `version`, `started_utc`, `last_heartbeat_utc`, `messages_processed`, `messages_failed`, `last_message_utc` | All services, every 5 s |
| `ingest_files` (step 13) | `file_id` PK, `original_name`, `stored_name`, `sha256`, `size_bytes`, `interchange_control` (`ISA13`), `status` (`PROCESSING` / `ACCEPTED` / `PARTIAL` / `REJECTED`), `error_code` (`F0xx`, file-level only), `detail`, `claims_total`, `claims_sent`, `claims_rejected`, `received_utc`, `completed_utc` | ClaimFileIngestSvc (§6.4) |
| `ingest_claims` (step 13) | (`file_id`, `seq`) PK, `claim_id` (`CLM01` as in the file, may be blank), `correlation_id` (null if not sent), `outcome` (`SENT` / `REJECTED`), `error_code` (`C0xx`), `detail`, `segment_no` | ClaimFileIngestSvc; the API joins it to `claims` on `correlation_id` to show which file a claim came from |

**`claim_events.event_type` values:**

`RECEIVED`, `DUPLICATE_SUBMISSION`, `FORWARDED`, `VALIDATED`, `REJECTED`, `ADJUDICATED`, `RESULT_PUBLISHED`, `RETRY`, `ERROR`

---

## 6. Windows Services – Detailed Behavior

All three services share the same skeleton (`services/common`):

- **Service control:** a Win32 service (`ServiceMain`, `RegisterServiceCtrlHandlerEx`) handling `SERVICE_CONTROL_STOP` / `SHUTDOWN`. Supports `--console` (run in the foreground for debugging), `--install` and `--uninstall`, and `--instance <n>` for an extra instance on the same queue (section 7, "Concurrency").
- **Main loop:** single-threaded:
  ```
  loop until stop requested:
      tx = MQBeginTransaction()
      msg = MQReceiveMessage(input_queue, timeout = 1000 ms, tx)
      if timeout: tx.Abort(); heartbeat_if_due(); continue
      handle(msg, tx)                // service-specific, see below
      tx.Commit()  (or Abort on exception → redelivery)
  ```
- **Graceful stop:** finish the current message, then exit within 5 s.
- **Shared code:** the loop is `RunMessageLoop` in `common/message_loop.h`. Each service supplies an `IMessageHandler`; `common/claim_messages.h` builds every outgoing message from a stored claim, and `RouteToErrorQueue` is the one way to send a bad message to `harbor.claims.error`; handlers send through an `IOutput` (`Route::Validate` / `Adjudicate` / `Result` / `Error`), which in production joins the message's MSMQ transaction and in unit tests just records the sends. A message whose handler throws goes back to the queue after a 1 s back-off; `AttemptTracker` (same header) counts the failures in `message_attempts` and turns the message into a poison message after `max_attempts` (section 7).
- **Heartbeat:** upsert into `service_heartbeats` every 5 s (state, PID, counters).
- **Logging:** Windows Event Log (source `HarborClaims.<Service>`) for start/stop/errors, plus a rolling file log at `C:\ProgramData\HarborClaims\logs\<service>.log`.
- **Envelope check** on every message: `magic`, `version`, the expected `msg_type`, and that `body_length` equals the actual body size. On failure, the raw bytes go to `harbor.claims.error` with code `BAD_ENVELOPE` (no retry; it's poison by definition).

---

### 6.1 ClaimIntakeSvc (`HarborClaimIntake`) – "front door"

**Purpose:** accept claims from the outside world, save them, and pass them on for validation.

| | |
|---|---|
| **Reads** | `harbor.claims.intake` (`ClaimSubmit`, type 1) |
| **Writes DB** | `claims` (INSERT, status `RECEIVED`), `claim_events`, `error_log`, `message_attempts`, `service_heartbeats` |
| **Sends** | `harbor.claims.validate` (`ClaimReceived`, type 2); `harbor.claims.error` (bad messages) |
| **Does NOT** | Apply business rules, read reference tables, calculate money |

**Processing steps:**

1. Receive the message inside an MSMQ transaction.
2. **Envelope check** (magic / version / type 1 / length). Failure → `harbor.claims.error` `ERR:BAD_ENVELOPE:Intake`, an `error_log` row, commit (the message is consumed).
3. **Field check (structural only):** `claim_id` not blank; `units` ≥ 1; `service_date` is a valid date; the header's `correlation_id` is a GUID (it becomes `PROPID_M_CORRELATIONID` on every later message); every text field is printable ASCII (it could not be normalized or stored as clean text otherwise). All problems are reported together in `error_log.detail`. Failure → `harbor.claims.error` `ERR:BAD_FIELDS:Intake` + `error_log`. No claim row is created because the data isn't trustworthy.

   On `harbor.claims.error` (steps 2 and 3) the message is the original bytes unchanged, with the sender's own correlation ID and app-specific value. `error_log` records the input queue, the MSMQ message ID, the code, the reason and the raw bytes.
4. **Normalize:** trim and upper-case the string fields.
5. **Idempotency check:** look up `claim_id` in `claims`:
   - **Not found:** INSERT the claim with status `RECEIVED` and `received_utc = now`; add event `RECEIVED`.
   - **Found, status `RECEIVED`:** this is a redelivery after a crash. Don't re-insert; re-forward the claim (step 6). What is forwarded is the **stored** claim with its original correlation ID, so the database and the pipeline never disagree even if the second copy differs.
   - **Found, any later status:** add event `DUPLICATE_SUBMISSION`, don't forward, commit.
6. Send `ClaimReceived` to `harbor.claims.validate` in the **same MSMQ transaction**, with the correlation ID unchanged. Add event `FORWARDED`.
7. Commit the SQLite transaction, then the MSMQ transaction.

---

### 6.2 ClaimValidatorSvc (`HarborClaimValidator`) – "business rules"

**Purpose:** decide whether a claim is eligible for payment, and enrich it with plan details.

| | |
|---|---|
| **Reads** | `harbor.claims.validate` (`ClaimReceived`, type 2) |
| **Reads DB** | `patients`, `providers`, `payer_plans`, `fee_schedule`, `claims` (status / duplicate check) |
| **Writes DB** | `claims` (UPDATE status → `VALIDATED` or `REJECTED`, `plan_code`, `reject_code`, `reject_reason`, `validated_utc`), `claim_events` |
| **Sends** | Valid → `harbor.claims.adjudicate` (`ClaimValidated`, type 3). Rejected → `harbor.claims.result` (`ClaimResult` status `REJECTED`). Technical failure → `harbor.claims.error` |

**Validation rules (evaluated in order; the first failure wins):**

| Code | Rule | Data used |
|---|---|---|
| `V001` | `claim_id` matches `^CLM-\d{6}$` | message |
| `V002` | Patient exists in `patients` | `patients` |
| `V003` | Patient's `payer_code` = the claim's `payer_code`, and `coverage_start ≤ service_date ≤ coverage_end` | `patients` |
| `V004` | Provider NPI is 10 digits, exists and `active = 1` | `providers` |
| `V005` | (`payer_code`, `cpt_code`) exists in `fee_schedule` (`SELF` payer skips this rule) | `fee_schedule` |
| `V006` | `0 < billed_amount_cents ≤ 100000000` ($1,000,000) | message |
| `V007` | Timely filing: `service_date` is not in the future and no more than 365 days old | message, clock |
| `V008` | Not a duplicate service: no other `ADJUDICATED` claim with the same patient + provider + CPT + service_date | `claims` |

**Which data the rules read:** the message only names the claim (`claim_id`). The rules read the **stored** claim row, which Intake wrote with exactly the fields it forwarded. That way the decision, any later re-send and what the UI shows can never disagree. "Data used: message" in the table above means the claim's own fields.

**Before the rules:** the envelope check (`ERR:BAD_ENVELOPE:Validator`), then the claim must exist in `claims`. If it doesn't, the raw message goes to `harbor.claims.error` as `ERR:UNKNOWN_CLAIM:Validator` with an `error_log` row, and is consumed. Retrying can't help, because Intake commits the row before the message becomes visible. A patient whose `plan_code` is missing from `payer_plans` is a reference-data fault, not a rejection: the message is retried (step 7 caps the retries).

**Idempotency:** if the claim's status is already `VALIDATED` or `REJECTED`, re-send the same downstream message (in case of a crash) and commit. If the status is `ADJUDICATED`, skip. Re-sends are rebuilt from the stored row (plan, reject code, `processed_utc = validated_utc`), so they match the first message byte for byte apart from the header's `created_utc`, and add no new events. `ERROR` claims are skipped like `ADJUDICATED` ones.

**Dates:** "today" for V007 is the current UTC calendar day. `service_date` equal to today, or exactly `timely_filing_days` old, passes. Coverage dates are inclusive.

**On pass:** update the status to `VALIDATED` with `plan_code`; add event `VALIDATED`; send `ClaimValidated` (with `plan_code`, `coinsurance_bps`, `copay_cents`).
**On fail:** update the status to `REJECTED` with `reject_code` and `reject_reason`; add events `REJECTED` and `RESULT_PUBLISHED`; send `ClaimResult` (status `REJECTED`) to `harbor.claims.result`.

---

### 6.3 ClaimAdjudicatorSvc (`HarborClaimAdjudicator`) – "pricing & payment"

**Purpose:** calculate what the payer pays and what the patient owes, update the patient's deductible, and publish the result.

| | |
|---|---|
| **Reads** | `harbor.claims.adjudicate` (`ClaimValidated`, type 3) |
| **Reads DB** | `fee_schedule`, `patients` (deductible), `claims` (status) |
| **Writes DB** | `adjudications` (INSERT), `claims` (UPDATE → `ADJUDICATED`, `adjudicated_utc`), `patients.deductible_remaining_cents` (UPDATE), `claim_events` |
| **Sends** | `harbor.claims.result` (`ClaimResult` status `ADJUDICATED`); `harbor.claims.error` on technical failure |

**Adjudication formula (deterministic, integer cents):**

```
fee           = fee_schedule.allowed_amount_cents(payer, cpt)        // SELF payer: fee = billed per unit
allowed       = min(billed_amount_cents, fee * units)
copay         = min(copay_cents, allowed)
remaining     = allowed - copay
deductible    = min(patient.deductible_remaining_cents, remaining)
remaining     = remaining - deductible
coinsurance   = (remaining * coinsurance_bps + 5000) / 10000         // round half-up to the cent
paid          = remaining - coinsurance
patient_resp  = copay + deductible + coinsurance
invariant:      allowed == paid + patient_resp

SELF payer    → paid = 0, patient_resp = allowed
patient.deductible_remaining_cents -= deductible
```

**Inputs:** `copay_cents` and `coinsurance_bps` come from the `ClaimValidated` enrichment (that is what it is for). The claim's own fields (billed amount, units, payer, CPT, patient) come from the **stored** claim row, as in the Validator. The fee and the patient's remaining deductible come from the reference tables at adjudication time.

**SELF payer:** `allowed = billed` (units don't matter), `copay = deductible = 0`, `coinsurance = allowed`, `paid = 0`. The patient's deductible is **not** used.

**Before calculating:** the envelope check (`ERR:BAD_ENVELOPE:Adjudicator`), then the claim must exist (`ERR:UNKNOWN_CLAIM:Adjudicator`, consumed). A claim that has no `adjudications` row and isn't `VALIDATED` goes to `harbor.claims.error` as `ERR:BAD_STATE:Adjudicator` and is consumed. A missing fee or patient is a reference-data fault, so the message is retried (step 7 caps the retries). The schema's checks (`allowed = paid + patient_resp`, deductible never below 0) are a second safety net behind the code's own balance check.

**Idempotency:** if an `adjudications` row already exists for the claim, don't recalculate (the deductible must never be applied twice). Re-publish the stored result and commit. The re-published `ClaimResult` is built from the stored row (`processed_utc = adjudicated_utc`) and adds no events.

**Steps:** in **one SQLite transaction**, insert into `adjudications`, update the claim, update the patient deductible, and add events `ADJUDICATED` and `RESULT_PUBLISHED`. Then send `ClaimResult` in the MSMQ transaction, commit SQLite, and commit MSMQ.

---

### 6.4 ClaimFileIngestSvc (`HarborClaimFileIngest`) – "file drop" (step 13)

**Purpose:** the way most real claims arrive. Submitters (practices, billing companies, clearinghouses) drop **X12 837 Professional** files into a folder. This service picks each file up, checks the file and every claim in it, and puts the good claims on `harbor.claims.intake` as `ClaimSubmit` messages. From there they follow the normal pipeline. This gives a **gate in front of the pipeline**: broken files and structurally broken claims are stopped and reported back to the submitter before anything enters the system, so both valid and invalid input can be tested at the door.

| | |
|---|---|
| **Reads** | Files in `edi\inbox\` (§11 `[file_ingest]`) |
| **Writes DB** | `ingest_files`, `ingest_claims` (§5.2), `service_heartbeats` |
| **Sends** | `harbor.claims.intake` (`ClaimSubmit`, type 1, label `ClaimSubmit`) |
| **Writes files** | The file moves `inbox\` → `processing\` → `archive\` (at least one claim sent) or `rejected\` (none sent), with an acknowledgment `<file>.ack.json` next to it |
| **Does NOT** | Read reference tables or apply business rules (V001–V008 stay with the Validator), write `claims` or `claim_events` (Intake does) |

**Split of checks — who stops what:**

| Layer | Checks | Result |
|---|---|---|
| **File gate** (this service), file level | The X12 envelope and the file itself (codes `F001`–`F010` below) | Whole file → `rejected\`, nothing sent |
| **File gate**, claim level | Each claim can be turned into a valid `ClaimSubmit` (codes `C001`–`C009`) | That claim is left out and listed in the ack; the other claims go on |
| **Intake** (§6.1) | Message envelope and structural fields | `harbor.claims.error` (should never fire for gated claims) |
| **Validator** (§6.2) | Business rules V001–V008 | Claim `REJECTED`, `ClaimResult` on `harbor.claims.result` |

So a claim with an unknown patient or an inactive provider passes the gate and is **rejected by the Validator**, exactly as if it had come through `POST /api/claims`. A claim whose amount isn't a number, or that has no procedure line, never reaches the queue.

#### 6.4.1 Supported X12 837P subset

The file must be an X12 5010 837 Professional (`GS08` / `ST03` = `005010X222A1`). The service reads only the segments it needs; every other segment (`PER`, `N3`, `N4`, `DMG`, `REF`, `PRV`, `CLM`-level `DTP` other than 472, …) is allowed and ignored, as real files are full of them.

- **Delimiters** come from the `ISA` segment, which is fixed-width (106 characters): element separator = character 4, repetition separator = `ISA11`, component separator = `ISA16`, segment terminator = the character after `ISA16`. CR and/or LF after a segment terminator are ignored, so both one-line and one-segment-per-line files work.
- **Hierarchy:** `HL` 20 (billing provider) → `HL` 22 (subscriber) → `CLM`. The patient is the subscriber (`SBR02` = `18`). A dependent patient loop (`HL` 23) is not supported (`C007`).
- **One service line per claim**, because `ClaimSubmit` carries one CPT code. Several `LX`/`SV1` lines → `C005`.

| `ClaimSubmit` field (§4.2) | From | Conversion |
|---|---|---|
| `claim_id` | `CLM01` (patient control number) | As is (Intake normalizes); V001 checks the `CLM-######` format later |
| `patient_id` | `NM1*IL` `NM109` (loop 2010BA, subscriber member ID) | As is |
| `provider_npi` | `NM1*82` `NM109` (rendering provider, loop 2310B) if present, else `NM1*85` `NM109` (billing provider, loop 2010AA); qualifier `NM108` must be `XX` | As is |
| `payer_code` | `NM1*PR` `NM109` (loop 2010BB, payer ID) | As is (`PAYER-A`, `PAYER-B`, `GOVT-B`, `SELF` for the demo) |
| `service_date` | `DTP*472*D8` on the service line, else on the claim (loop 2300) | `CCYYMMDD`; `RD8` ranges → `C007` |
| `cpt_code` | `SV101` component 2, qualifier component 1 must be `HC` | As is |
| `icd10_code` | `HI01` with qualifier `ABK` (principal ICD-10) | X12 has no decimal point: `J069` → `J06.9` (a dot after the 3rd character when longer than 3) |
| `units` | `SV104`, unit qualifier `SV103` = `UN` | Whole number 1–65535 |
| `billed_amount_cents` | `SV102`, which must equal `CLM02` | Decimal with up to 2 places → integer cents, parsed as text (never via floating point) |
| header `correlation_id` | – | Name-based GUID: UUID v5 in the URL namespace (`6ba7b811-9dad-11d1-80b4-00c04fd430c8`) of the name `hcedi:<file SHA-256, lower-case hex>:<claim sequence in file>`, so re-processing the same file produces the same IDs. Python: `uuid.uuid5(uuid.NAMESPACE_URL, name)` |

**Example** (one claim, the §10.1 happy path; line breaks after `~` for readability):

```
ISA*00*          *00*          *ZZ*SUBMITTER01    *ZZ*HARBOR         *261105*1200*^*00501*000000001*0*T*:~
GS*HC*SUBMITTER01*HARBOR*20261105*1200*1*X*005010X222A1~
ST*837*0001*005010X222A1~
BHT*0019*00*BATCH0001*20261105*1200*CH~
HL*1**20*1~
NM1*85*2*DEMO CLINIC*****XX*1234567893~
HL*2*1*22*0~
SBR*P*18*******CI~
NM1*IL*1*DOE*JOHN****MI*P-1001~
NM1*PR*2*BLUE CROSS*****PI*PAYER-A~
CLM*CLM-000123*150***11:B:1*Y*A*Y*Y~
HI*ABK:J069~
LX*1~
SV1*HC:99213*150*UN*1***1~
DTP*472*D8*20261105~
SE*14*0001~
GE*1*1~
IEA*1*000000001~
```

#### 6.4.2 Error codes

**File level** (the whole file goes to `rejected\`, no claim is sent):

| Code | Meaning |
|---|---|
| `F001` | Not an X12 interchange: empty, doesn't start with `ISA`, or the `ISA` segment isn't 106 characters |
| `F002` | `IEA02` ≠ `ISA13`, or `IEA01` ≠ the number of `GS` groups |
| `F003` | `GE02` ≠ `GS06`, or `GE01` ≠ the number of `ST` transaction sets |
| `F004` | `SE02` ≠ `ST02`, or `SE01` ≠ the number of segments from `ST` to `SE` inclusive |
| `F005` | Not an 837 Professional 5010 (`ST01` ≠ `837`, or `GS08`/`ST03` ≠ `005010X222A1`) |
| `F006` | Broken structure: segment outside an envelope, missing `BHT`, missing or misnumbered `HL` parent, `CLM` outside a subscriber `HL` |
| `F007` | Too large: more than `max_file_bytes` or more than `max_claims_per_file` claims |
| `F008` | Bytes outside printable ASCII (other than CR/LF) |
| `F009` | Duplicate: a file with the same SHA-256 was already `ACCEPTED` or `PARTIAL` |
| `F010` | Interchange control number (`ISA13`) already used by a file that was `ACCEPTED` or `PARTIAL` (a resend with small changes under the same envelope). Matched on `ISA13` alone: the PoC has one submitter, so there is no sender column |

**Claim level** (only this claim is left out; the ack names it by `CLM01` and its sequence number in the file):

| Code | Meaning |
|---|---|
| `C001` | Required segment missing for this claim: `NM1*85`, `NM1*IL`, `NM1*PR`, `HI` (`ABK`), `SV1`, `DTP*472` |
| `C002` | A value doesn't fit `ClaimSubmit`: blank or longer than the §4.2 field (e.g. `CLM01` > 20 characters), NPI not 10 characters, ICD-10 longer than 8 after adding the dot |
| `C003` | Bad number: `CLM02`/`SV102` not a non-negative decimal with at most 2 places, units not a whole number 1–65535 |
| `C004` | `CLM02` (claim total) ≠ `SV102` (line charge) |
| `C005` | More than one service line |
| `C006` | `DTP*472` is not a real calendar date |
| `C007` | Unsupported form: dependent patient loop (`HL` 23), procedure qualifier other than `HC`, unit qualifier other than `UN`, date range (`RD8`), NPI qualifier other than `XX` |
| `C008` | Same `CLM01` as an earlier claim in the same file (the first one is kept) |
| `C009` | Same `CLM01` as a claim an **earlier file** already sent into the pipeline (`ingest_claims` row `SENT` in another file): a regenerated resend. The detail names that file and the claim's number in it |

The claim checks run in code order and the first failing one is reported (one code per claim). `C006` applies to `D8` dates only; any other date format is `C007`. `C008` compares `CLM01` trimmed and upper-cased (as Intake stores it) with the earlier claims of the file that were **kept**, so if the first copy fails another check, the second one is sent. `C009` compares the same way, and only with claims that were `SENT`: a claim that failed the gate earlier may be sent again once fixed. Neither `F010` nor `C009` counts the file's own rows, so a file re-processed after a crash is not flagged by itself. `C009` makes the file gate the first line of duplicate defence; Intake's `DUPLICATE_SUBMISSION` rule (§6.1 step 5) stays as the second. A genuine correction (a replacement claim, `CLM05-3` frequency code `7`) is not supported, so it is stopped by `C009` too.

A file whose claims all fail is `REJECTED` (it goes to `rejected\`, `file_errors` empty, `detail` = "every claim in the file was rejected") even though its envelope is fine. So is a file with a valid envelope and no `CLM` at all ("the file has no claims").

#### 6.4.3 Processing steps

1. **Poll** `inbox\` every `poll_sec`. Only names matching `file_patterns` are considered; other files are left alone (logged once).
2. **Wait until the file is complete:** its size and last-write time are unchanged since the previous poll **and** it can be opened with no sharing (no other process has it open). Submitters should still write to a temporary name and rename, but a slow copy is never read half-way.
3. **Claim it:** move it to `processing\<UTC yyyyMMddTHHmmssfff>_<original name>` (same volume, atomic). The prefix keeps two drops with the same name apart. INSERT an `ingest_files` row with status `PROCESSING` and its SHA-256 (own small SQLite transaction, so the UI shows it at once).
4. **Duplicate check** on the SHA-256 (`F009`).
5. **Parse and check the envelope** (`F001`–`F008`), then the interchange control number (`F010`). On failure: update the row to `REJECTED` with the code, write the ack, move the file to `rejected\`. Done.
6. **Build each claim** and check it (`C001`–`C008`), then whether an earlier file already sent it (`C009`).
7. **Send** every good claim to `harbor.claims.intake` in **one MSMQ transaction**, then commit it. All or none of the file's good claims reach the queue.
8. In **one SQLite transaction**: update `ingest_files` (status `ACCEPTED` if all claims went, `PARTIAL` if some did, `REJECTED` if none) and insert one `ingest_claims` row per claim (`SENT` or `REJECTED` with its code).
9. **Ack:** write `<stored name>.ack.json` (to a temporary name, then rename) into the target folder, then move the file next to it. A file in `archive\` or `rejected\` therefore always has its ack.

**Technical failures** (database busy, MSMQ down, disk): the file stays in `processing\` with its row still `PROCESSING`, the error is logged, and the file is tried again on the next poll. Several files in one poll are taken in name order.

**Acknowledgment** (`.ack.json`, a simplified stand-in for the X12 999 and 277CA a real clearinghouse returns). It is built only from the `ingest_files` / `ingest_claims` rows, so an ack rewritten after a crash is identical to the first one:

```json
{ "file": "20261113T101500123_batch1.837", "original_name": "batch1.837", "sha256": "…", "status": "PARTIAL",
  "interchange_control": "000000001", "received_utc": 1794564900123, "completed_utc": 1794564900456,
  "file_errors": [],
  "claims_total": 3, "claims_sent": 2, "claims_rejected": 1,
  "sent":     [ { "seq": 1, "claim_id": "CLM-000123", "correlation_id": "…" }, … ],
  "rejected": [ { "seq": 3, "claim_id": "CLM-000125", "code": "C004", "detail": "CLM02 150.00 <> SV102 140.00", "segment": 41 } ] }
```

A file-level rejection lists one entry, `"file_errors": [ { "code": "F004", "detail": "segment 17: SE01 says 99 segments, the transaction set has 14" } ]`; `interchange_control` is `null` when the `ISA` could not be read.

**Crash safety and idempotency** (the same "at least once + idempotent consumer" approach as §7). Files left in `processing\` are resumed first when the service starts:

| Crash point | On restart |
|---|---|
| Before the MSMQ commit (step 7) | Nothing was sent; the file is processed again from step 4 |
| After the MSMQ commit, before the SQLite commit (step 8) | The file is processed again and its claims are **sent again with the same correlation IDs**. Intake's idempotency check (§6.1 step 5) stops a second claim row: a claim still `RECEIVED` is re-forwarded, a later one gets a `DUPLICATE_SUBMISSION` event. No claim is lost or doubled |
| After the SQLite commit, before the move (step 9) | The row is already final, so only the ack is rewritten from the database and the file moved |

**Service shell:** the same host as the other services (§6: SCM, `--console`, `--install`, heartbeat as `FileIngest`, Event Log source `HarborClaims.FileIngest`, file log), but a **polling loop instead of the message loop**. In the heartbeat, `messages_processed` counts completed files and `messages_failed` counts `REJECTED` files. Graceful stop finishes the current file. The service creates the four folders at start; they inherit the data folder's Modify grant from `Setup-Db.ps1`, so a non-admin user (and a test) can drop files.

**Test hook:** `crash_after_queue_commit` (§11 `[test_hooks]`) exits with code 99 between steps 7 and 8, the interesting crash point in the table above.

---

## 7. Processing Guarantees, Transactions & Failure Handling

| Concern | Design |
|---|---|
| **Atomic receive + send** | One MSMQ internal transaction (`MQBeginTransaction`) covers receiving the input and sending the output(s). |
| **MSMQ + SQLite** | Can't share a distributed transaction (SQLite doesn't support DTC). Order: *SQLite commit → MSMQ commit*. If the service crashes between the two, MSMQ redelivers the message and the idempotency checks in each service (§6) prevent duplicate side effects. Guarantee: **at-least-once delivery with idempotent consumers, giving effectively-once results.** |
| **Transient failures** (DB busy, disk) | Abort the MSMQ transaction → the message returns to the queue → increment `message_attempts.attempts`, log `RETRY`, back off for 1 s. |
| **Poison messages** | After **3 attempts** (`max_attempts`), the next delivery skips the handler: send the raw message to `harbor.claims.error` (`ERR:MAX_RETRIES:<svc>`), write `error_log`, set the claim status to `ERROR` and add an `ERROR` event (if the claim is known), delete the `message_attempts` row, commit. The handler therefore sees a message at most 3 times. A claim already `ADJUDICATED` or `REJECTED` keeps its status (its result is already on `harbor.claims.result`); only the `ERROR` event is added. A success after earlier failures deletes the `message_attempts` row. If the failure itself cannot be recorded (e.g. the database is locked), it is logged and not counted. The `message_attempts` row is deleted only after the MSMQ commit: if the poison delivery's commit fails, the count survives, the redelivery is poison again at once without reaching the handler, and only the `harbor.claims.error` copy is sent again (the `error_log` row, `ERROR` event and claim status are already committed). |
| **Ordering** | Not guaranteed across claims; each claim's own steps are naturally ordered by the pipeline. Claims are paid in the order they reach the Adjudicator, so the order decides which claim uses a patient's deductible. A message that arrives too early is refused, not held: a `ClaimReceived` before its claim row exists is `UNKNOWN_CLAIM`, a `ClaimValidated` for a claim that is not `VALIDATED` is `BAD_STATE`; the claim's own later messages still take it through. A stale copy that arrives after the claim has moved on is handled by the idempotency rules in section 6. **Known gap:** `V008` only counts claims that are already `ADJUDICATED`, so two claims for the same service that are both validated before either is adjudicated are both paid (left as is until the design decides). |
| **Concurrency** | One consumer thread per service; SQLite WAL with `busy_timeout = 5000`; every handler writes inside `BEGIN IMMEDIATE` and makes its idempotency decision on the row it reads under that lock. Several producers may send to `harbor.claims.intake` at once (section 3). **Extra instances** (competing consumers): `<exe> --instance <n>` (n = 2–99) runs another copy of Intake, Validator or Adjudicator on the same input queue; `--install --instance <n>` registers it as `<service name>_<n>`. MSMQ gives each message to one instance. An instance heartbeats as `<short name>-<n>` (e.g. `Validator-2`) and logs to `<short name>-<n>.log`; events, `error_log` rows, the Event Log source and the poison-message attempt counts stay under the service's own name. ClaimFileIngestSvc refuses `--instance` (exit code 3): one instance owns the inbox. Running several instances is a capability, not part of a regular test run. |
| **Service down** | Messages queue up in that service's input queue (visible in the UI); processing resumes on restart with nothing lost. A service that crashes or exits with an error is restarted by the SCM (section 11, "Recovery"). |
| **MSMQ down** | Every service depends on MSMQ. An operator who stops MSMQ (`Stop-Service MSMQ -Force`) stops the services first; they stop cleanly and stay stopped until `Start-All.ps1`. If MSMQ crashes, a service's next receive fails, it exits with code 1, and its recovery restart starts MSMQ again as its dependency. Messages in the transactional queues survive either way. |
| **Hung service** | To the SCM a hung process is still RUNNING; the heartbeat shows it: the API marks a service `stale` when its heartbeat says RUNNING but is older than 15 s. A claim the hung service had already received stays in its input queue's count, but inside its open transaction, so a peek cannot see it and the queue shows no oldest-message age for it. |

---

## 8. Monitoring API (FastAPI)

**Location:** `api`. Runs on `http://localhost:8740`. CORS allows `http://localhost:4240`.

Mostly read-only (the two demo `POST`s are the only writes). It **never** processes claims itself. Data sources: the SQLite file (read-only connection), the file-drop folders of section 6.4 (`[file_ingest]` in `config.ini`), MSMQ (`MSMQ.MSMQManagement` COM object for queue depth; `MSMQQueue.Peek*` for previews), and the Windows Service Control Manager (pywin32).

| Method & path | Returns | Source |
|---|---|---|
| `GET /api/health` | API status | – |
| `GET /api/services` | For each service: SCM state (Running/Stopped/…), PID, uptime, heartbeat age, processed/failed counts, last message time, `stale` flag (heartbeat > 15 s) | SCM + `service_heartbeats` |
| `GET /api/queues` | For each queue: message count, oldest message age | MSMQ |
| `GET /api/queues/{name}/messages?top=20` | Peeked messages with label, correlation ID, size, arrival time, **decoded header and body**, hex dump | MSMQ (peek, non-destructive) |
| `GET /api/claims?status=&payer=&from=&to=&q=&page=&size=` | Paged claim list | `claims` |
| `GET /api/claims/{claim_id}` | Claim, adjudication breakdown, event timeline | `claims`, `adjudications`, `claim_events` |
| `GET /api/stats` | Counts by status (today / all), throughput (last 5/15/60 min), average and p95 end-to-end latency (`received_utc` → `adjudicated_utc`), rejection rate by code | `claims` |
| `GET /api/errors?service=&page=` | Error log entries (raw body as hex) | `error_log` |
| `GET /api/reference/{patients\|providers\|plans\|fees}` | Reference data (for the UI submit form) | reference tables |
| `POST /api/claims` | **Demo only:** builds a `ClaimSubmit` binary message and sends it to `harbor.claims.intake`; returns `{claim_id, correlation_id}` | MSMQ send |
| `GET /api/files?status=&q=&page=&size=` (step 13) | Paged list of the 837 files the File Ingest service has seen | `ingest_files` |
| `GET /api/files/{file_id}` (step 13) | One file, each of its claims with its gate outcome and where it is in the pipeline now, and its ack | `ingest_files`, `ingest_claims` joined to `claims`; the `.ack.json` in `archive_dir` / `rejected_dir` |
| `POST /api/files?name=` (step 13) | **Demo only:** writes the request body, as is, into the inbox (`[file_ingest] inbox_dir`), where the service picks it up | File system |

**Running it:** `python -m claimsapi [--port 8740] [--config <config.ini>]` (package `api`, installed with `pip install -e api`). It reads the services' own `config.ini` (section 11) for the database path and queue names, so it always looks at what the services use. Environment overrides: `CLAIMSAPI_CONFIG`, `CLAIMSAPI_HOST`, `CLAIMSAPI_PORT`, `CLAIMSAPI_CORS_ORIGINS`, `CLAIMSAPI_STALE_AFTER_SEC`, `CLAIMSAPI_UI_DIR`. With `--ui-dir <dir>` (or `CLAIMSAPI_UI_DIR`) the API also serves the built Angular UI (section 9) at `/`: files of the build as they are, `index.html` for any other path that is not under `/api` (deep links such as `/claims/CLM-000123`), never a file outside that folder; a missing build stops the start-up. Without it, `/` is a 404. Without the database, `/api/health` still answers (with `database: "error: ..."`) and the data endpoints return **503**.

#### 8.1 Response fields

Times are epoch milliseconds UTC (`*_utc`), ages and uptimes are seconds. Database rows are returned with their section 5 column names.

| Endpoint | Fields |
|---|---|
| `/api/health` | `status` (`ok`), `version`, `time_utc`, `database` (`ok` or `error: ...`) |
| `/api/services` (list, pipeline order) | `key` (`file_ingest`/`intake`/`validator`/`adjudicator`), `name` (heartbeat name: `FileIngest`/`Intake`/`Validator`/`Adjudicator`; for File Ingest, processed = completed files and failed = `REJECTED` files), `scm_name`, `display_name`, `installed`, `scm_state` (`RUNNING`, `STOPPED`, ..., `NOT_INSTALLED`), `pid`, `heartbeat_state`, `started_utc`, `last_heartbeat_utc`, `heartbeat_age_sec`, `uptime_sec` (only while the heartbeat says `RUNNING`), `messages_processed`, `messages_failed`, `last_message_utc`, `stale` = heartbeat says `RUNNING` but is older than 15 s (e.g. the process was killed; a cleanly stopped service is not stale) |
| `/api/queues` (list, section 3 order) | `key` (`intake`/`validate`/`adjudicate`/`result`/`error`), `path`, `exists`, `count`, `oldest_age_sec` (null when empty) |
| `/api/queues/{key}/messages` | `key`, `path`, `count`, `messages[]`: `id`, `label`, `correlation_id` (GUID text, `""` if not a section 3 correlation ID), `app_specific`, `size`, `arrived_utc`, `type_name`, `header` (section 4.1 fields; `magic` as `0x4C434348`), `body` (section 4 fields of that type, text trimmed at the first NUL), `decode_error` (why `header`/`body` is null), `hex` (bytes as `49 4d 43 4c ...`) |
| `/api/claims` | `items[]` (`claims` rows plus `paid_cents` from `adjudications`, null until adjudicated; newest `received_utc` first), `page`, `size` (default 25, max 200), `total`. Filters: `status`, `payer` (case-insensitive), `from` / `to` = received date `YYYY-MM-DD` UTC, both inclusive, `q` = part of the claim ID, patient ID or correlation ID |
| `/api/claims/{claim_id}` | `claim` (row), `adjudication` (row or null), `events[]` (`claim_events` rows in order), `file` (step 13: `{file_id, original_name, seq}` of the 837 file whose `ingest_claims` row has the claim's correlation ID, the earliest if several; null for a claim sent straight to `harbor.claims.intake`); 404 if unknown |
| `POST /api/claims` | Request: the section 4.2 fields (`claim_id` optional, generated in the V001 format `CLM-` + 6 digits, not used by a stored claim; `correlation_id` optional GUID). Only what the message format cannot carry is refused (422: too long, non-ASCII, `units` outside 0-65535); business errors are sent on so Intake and the Validator handle them. Response **202** `{claim_id, correlation_id}` |
| `/api/stats` | `generated_utc`; `by_status.all` / `by_status.today` (received since UTC midnight): `{status: count}`; `throughput.last_{5,15,60}_min`: `completed` (ADJUDICATED by `adjudicated_utc`, REJECTED by `validated_utc`) and `per_minute`; `latency`: `count`, `avg_ms`, `p95_ms` (nearest rank) of `adjudicated_utc - received_utc`; `rejections`: `finished`, `rejected`, `rate` = rejected / finished, `by_code`; `files.all` / `files.today` (step 13, `ingest_files.received_utc` since UTC midnight): `received` (every file), `processing`, `accepted`, `partial`, `rejected` (all zero on a database from before step 13) |
| `/api/files` (step 13) | `items[]` (`ingest_files` rows, newest `received_utc` first), `page`, `size` (default 25, max 200), `total`. Filters: `status` (case-insensitive), `q` = part of the original or stored name (case-insensitive), the SHA-256 or `ISA13`. **503** on a database created before step 13 (no `ingest_*` tables; run `Setup-Db.ps1`) |
| `/api/files/{file_id}` (step 13) | `file` (row), `claims[]` (`ingest_claims` rows in `seq` order, each plus `pipeline_claim_id`, `claim_status`, `reject_code` from the `claims` row with the same correlation ID; null while Intake has not stored it, for a claim stopped at the gate, and for a resubmission Intake kept under an earlier correlation ID), `ack` (the `<stored_name>.ack.json` exactly as on disk, from `archive_dir` for `ACCEPTED` / `PARTIAL` or `rejected_dir` for `REJECTED`; null while `PROCESSING` or when it is missing or unreadable), `ack_path`; 404 if unknown |
| `POST /api/files?name=` (step 13) | Request body: the file's bytes (`application/octet-stream`). `name` must be a plain file name (1–200 printable ASCII characters, none of `\ / : * ? " < > \|`, not starting with a dot or space, not ending with a dot or space) matching `file_patterns` (else **422**); at most 2 × `max_file_bytes` (else **413**, leaving room to demo `F007`); a file of that name already waiting in the inbox → **409** (never overwritten); no inbox folder → **503**. Written to a temporary dot-name, then renamed, so the service never reads half a file. Content is not checked: broken files are the service's to report (§6.4.2). Response **202** `{name, size_bytes, sha256, inbox_path}` |
| `/api/errors` | `items[]` (`error_log` rows newest first, `raw_body` replaced by `raw_size` and `raw_hex`), `page`, `size`, `total`; filter `service` |
| `/api/reference/{kind}` | The table's rows: `patients`, `providers`, `plans` (`payer_plans`), `fees` (`fee_schedule`) |
**Live updates:** the UI polls every 2 s. A `GET /api/stream` Server-Sent Events endpoint is a later enhancement.

> The API is part of the AUT (it plays the role of the new microservices layer), so black-box tests cover it too.

---

## 9. Angular 20 UI – What the User Sees

**Location:** `ui`.

- **Stack:** Angular 20, standalone components, signals, zoneless change detection, Angular Material, HttpClient + RxJS `timer` for polling.
- **Selectors:** every interactive or asserted element has a `data-testid` attribute. State the tests check is also in attributes: `data-health` on service tiles (`running` / `stale` / `stopped` / `not-installed` / `other`), `data-level` on queues (`empty` / `ok` / `growing` / `busy` / `missing`), `data-status` on claim and file rows, `data-outcome` on a file's claim rows, `data-event-type` on timeline entries, `data-error-code` on error rows.
- **Where it runs:** the API serves the production build (`npm run build` → `ui/dist/claimsui/browser`) on its own port with `--ui-dir` (section 8), the same way the container does (section 15). The UI calls the API with relative `/api/...` URLs; `npm start` (the dev server on port 4240) proxies them to `http://127.0.0.1:8740`.
- **Live data:** each view polls every 2 s and restarts at once when its filters change. A failed poll keeps the last good data on screen with an error banner. The toolbar shows the API state: `ok`, `degraded` (the API answers but has no database) or `down`.

### 9.1 Dashboard (`/`) – "Is the pipeline healthy right now?"

```
┌─ Services ────────────────────────────────────────────────────────────────────────┐
│ [● Intake      RUNNING  hb 2s  ✓ 1,204  ✗ 3 ] [● Validator RUNNING hb 1s ✓ 1,201 ✗ 0] │
│ [● Adjudicator STOPPED  hb 47s ⚠ stale ✓ 1,050 ✗ 1]                                  │
├─ Pipeline ────────────────────────────────────────────────────────────────────────┤
│  harbor.claims.intake (0) ─► Intake ─► harbor.claims.validate (0) ─► Validator ─► harbor.claims.adjudicate (151!) ─► Adjudicator │
│                          └──────────────► harbor.claims.error (4) ◄──────────┘          └─► harbor.claims.result (1,212)  │
├─ Today ───────────────────────────────────────────────────────────────────────────┤
│ Received 1,207 │ Validated 1,051 │ Rejected 150 │ Adjudicated 1,050 │ Errors 4      │
│ Avg end-to-end 820 ms │ p95 1.9 s │ Throughput 42/min                               │
└───────────────────────────────────────────────────────────────────────────────────┘
```

- **Service tiles:** green/red state from the SCM, heartbeat age (amber when stale), processed and failed counters.
- **Pipeline diagram:** live queue depths. A depth above a threshold (10), or deeper than at the previous poll, is highlighted. This makes a stopped service obvious: its input queue grows. A queue links to its peek on the Queues page.
- **KPI row:** counts by status for today (Validated = VALIDATED + ADJUDICATED, since an adjudicated claim was validated first), the error count (all time), and latency, throughput and rejection rate from `/api/stats`.
- **Step 13:** a File Ingest tile first among the services; the pipeline diagram starts with "837 files ► File Ingest ►" before `harbor.claims.intake`; a **Files** KPI row (files received / accepted / partial / rejected today, from `/api/stats` `files.today`), each linking to the Files page filtered by that status. The row is left out when the API sends no `files` counts.

### 9.2 Claims (`/claims`) – "What happened to the claims?"

- **Table columns:** Claim ID, Patient, Payer, CPT, Service date, Billed, Paid, **Status chip** (RECEIVED grey, VALIDATED blue, ADJUDICATED green, REJECTED orange, ERROR red), Reject code, Received at, Latency.
- **Filters:** status, payer, date range, search by claim ID.
- **Behavior:** auto-refreshes, so rows move through the statuses live.

### 9.3 Claim detail (`/claims/:id`) – "Show me one claim's journey"

- **Header:** the claim fields and the correlation ID.
- **Timeline** (from `claim_events`), with the time each step took:
  `RECEIVED (Intake, 10:01:02.120)` → `FORWARDED (+4 ms)` → `VALIDATED (Validator, +210 ms)` → `ADJUDICATED (Adjudicator, +390 ms)` → `RESULT_PUBLISHED`
- **Adjudication breakdown:** Billed → Allowed → Copay → Deductible → Coinsurance → **Paid** / **Patient responsibility**.
- **Rejected claims:** the reject code and reason are shown instead.
- **Came in (step 13):** "claim *n* of file *name*" linking to the file's page, or "sent straight to harbor.claims.intake".

### 9.4 Queues (`/queues`) – "What's sitting in MSMQ?"

- Choose a queue and see a peek of the top N messages (non-destructive).
- For each message: label, correlation ID, arrival time, size, **decoded struct fields** and a **hex dump**.

### 9.5 Errors (`/errors`) – "What went wrong?"

- **Table columns:** time, service, error code (`BAD_ENVELOPE`, `BAD_FIELDS`, `MAX_RETRIES`, …), detail, MSMQ message ID.
- Expand a row to see the hex dump of the raw message.

### 9.6 Submit Claim (`/submit`) – demo only

- A form with drop-downs filled from the reference data, plus a **"Generate random valid / invalid claim"** button.
- Calls `POST /api/claims` and then opens the claim detail page so the user can watch it flow.
- The fields accept any value the message format can carry (the lists are suggestions), so the demo can send claims the rules reject. "Invalid" breaks one chosen rule, or a random one, from V001–V007; V008 is left out because it needs an adjudicated claim first. The claim detail page waits ("Waiting for CLM-… to arrive") while the API still answers 404.

### 9.7 Files (`/files`, `/files/:id`) – "Which 837 files came in, and what happened to them?" (step 13)

- **List:** file name (links to the detail), **status chip** (PROCESSING grey, ACCEPTED green, PARTIAL amber, REJECTED orange; `data-status` on the row, `data-name` = original name), claims in the file / sent / rejected, file error (`F0xx` and detail), `ISA13`, size, received at, how long the service took. Filters (in the URL, like the claims list): status, search by name / SHA-256 / `ISA13`. Auto-refreshes, so a new file shows `PROCESSING` and then its outcome.
- **Upload (demo only):** "Upload an 837 file" picks a local file and sends it with `POST /api/files` under its own name; the page confirms it ("Uploaded … bytes") or shows why it was refused, and highlights the new row once the service has taken it. Broken files are welcome: the service reports them.
- **Detail:** the file's fields (stored name, SHA-256, size, `ISA13`, counts, received / completed), the file error for a `REJECTED` file, a note while `PROCESSING`; one row per claim with `CLM01`, its gate outcome chip (SENT / REJECTED, `data-outcome`), `C0xx` code and reason, segment number, and **where it is in the pipeline now** (link to the claim page plus its status chip and reject code, "stopped at the gate", or "not stored by Intake (yet, or as a resubmission)"); and the **ack** as the submitter got it (the `.ack.json` content).

---

## 10. Worked Examples (End-to-End Data Flows)

**Seed data used:**

| Data | Values |
|---|---|
| Patient `P-1001` | Payer `PAYER-A`, plan `PA-PPO`, coverage 2026-01-01 → 2027-12-31, deductible remaining **$50.00** |
| Plan `PA-PPO` | Coinsurance **20%** (2000 bps), copay **$25.00** |
| Fee schedule `PAYER-A / 99213` | Allowed **$120.00** |
| Provider `1234567893` | Active |

### 10.1 Happy path – claim `CLM-000123`, billed $150.00, CPT 99213, 1 unit

| Step | Actor | Queue in → out | DB change | UI shows |
|---|---|---|---|---|
| 1 | Test/API | → `harbor.claims.intake` | – | `harbor.claims.intake` depth 1 |
| 2 | **Intake** | `harbor.claims.intake` → `harbor.claims.validate` | `claims` INSERT (RECEIVED); events RECEIVED, FORWARDED | Row appears: **RECEIVED** |
| 3 | **Validator** | `harbor.claims.validate` → `harbor.claims.adjudicate` | `claims` → VALIDATED, plan `PA-PPO`; event VALIDATED | Chip turns **VALIDATED** |
| 4 | **Adjudicator** | `harbor.claims.adjudicate` → `harbor.claims.result` | `adjudications` INSERT; `claims` → ADJUDICATED; `P-1001` deductible 5000 → **0**; events ADJUDICATED, RESULT_PUBLISHED | Chip turns **ADJUDICATED**; detail shows the breakdown |

**Adjudication math for step 4:**

| Line | Calculation | Amount |
|---|---|---|
| Allowed | min($150, $120 × 1) | **$120.00** |
| Copay | min($25, $120) | $25.00 → remaining $95.00 |
| Deductible | min($50, $95) | $50.00 → remaining $45.00 |
| Coinsurance | 20% × $45 | $9.00 |
| **Paid** | $45 − $9 | **$36.00** |
| **Patient responsibility** | $25 + $50 + $9 | **$84.00** |
| Check | $36 + $84 | = $120 ✓ |

**`ClaimResult` on `harbor.claims.result`:** `{CLM-000123, ADJUDICATED, "", 12000, 3600, 8400}`.

### 10.2 Business rejection – CPT `99999` (not in the fee schedule)

| Step | Actor | Result |
|---|---|---|
| 1 | Intake | Saves the claim as RECEIVED and forwards it |
| 2 | Validator | Rule **V005** fails → status **REJECTED**, `reject_code = V005`, reason "CPT 99999 not covered by payer PAYER-A" → `ClaimResult` with REJECTED on `harbor.claims.result`. **Nothing is sent to `harbor.claims.adjudicate`.** |

In the UI the chip turns orange, and the detail page shows the reject reason and a timeline that ends at REJECTED.

### 10.3 Malformed message – wrong `magic` bytes

| Step | Actor | Result |
|---|---|---|
| 1 | Intake | Envelope check fails → raw bytes go to `harbor.claims.error` with label `ERR:BAD_ENVELOPE:Intake`; `error_log` row with `raw_body`; **no `claims` row** |

In the UI the Errors count goes up by 1, and the Errors page shows the hex dump.

### 10.4 Service outage – Adjudicator stopped, 10 claims submitted

| Effect | Where it shows |
|---|---|
| Intake and Validator process all 10; the claims stay **VALIDATED** | Claims page |
| `harbor.claims.adjudicate` depth = 10; Adjudicator tile is red and its heartbeat goes stale | Dashboard |
| After restart, the queue drains to 0 and all 10 claims become **ADJUDICATED**, with no duplicates or losses | Dashboard + Claims page |

### 10.5 Crash mid-transaction – Adjudicator killed after the SQLite commit, before the MSMQ commit

| Step | Result |
|---|---|
| Crash | The message is redelivered on restart |
| Restart | The idempotency check finds the existing `adjudications` row → the result is re-published and **the deductible is not applied twice** |

A test can verify that the patient deductible changed exactly once.

---

## 11. Configuration, Logging & Deployment

**Configuration file:** `C:\ProgramData\HarborClaims\config.ini`, read at service start.

```ini
[common]
db_path        = C:\ProgramData\HarborClaims\claims.db
log_dir        = C:\ProgramData\HarborClaims\logs
log_level      = INFO
heartbeat_sec  = 5
max_attempts   = 3

[queues]
intake         = .\private$\harbor.claims.intake
validate       = .\private$\harbor.claims.validate
adjudicate     = .\private$\harbor.claims.adjudicate
result         = .\private$\harbor.claims.result
error          = .\private$\harbor.claims.error

[validator]
timely_filing_days = 365
max_billed_cents   = 100000000

[file_ingest]
; ClaimFileIngestSvc (section 6.4, step 13)
inbox_dir           = C:\ProgramData\HarborClaims\edi\inbox
processing_dir      = C:\ProgramData\HarborClaims\edi\processing
archive_dir         = C:\ProgramData\HarborClaims\edi\archive
rejected_dir        = C:\ProgramData\HarborClaims\edi\rejected
poll_sec            = 2
file_patterns       = *.837;*.x12;*.edi
max_file_bytes      = 10485760
max_claims_per_file = 5000

[test_hooks]
; Fault injection for resilience tests. Off by default; ignored unless enabled.
enabled              = false
crash_after_db_commit = false
crash_after_queue_commit = false
; fault injection in Intake, Validator and Adjudicator (white-box tests; counts from start-up, 1-based)
fail_sends             =        ; e.g. 1 or 1-3: those MSMQ sends throw, as if MSMQ refused them
fail_commits           =        ; those message commits fail after the handler's SQLite commit
delay_before_commit_ms = 0      ; wait between the SQLite and the MSMQ commit of every message

[defects]
; Planted defects for test platforms. None by default; CLAIMSVC_DEFECTS wins when it is set.
enabled                =        ; e.g. units_ignored,coinsurance_truncates
```

`crash_after_db_commit` (all three services): after the handler's SQLite commit and before the MSMQ commit, the service logs the event and terminates itself with exit code **99**, so MSMQ aborts the transaction and redelivers the message. A test writes a copy of `config.ini` with the hook on and runs a `--console` service on it; the shared `config.ini` is never edited. `crash_after_queue_commit` (ClaimFileIngestSvc only): exit 99 after the MSMQ commit of a file's claims, before its SQLite commit (§6.4.3).

`fail_sends`, `fail_commits`, `delay_before_commit_ms` (the three message-loop services): drive the retry, poison and idempotency paths of a running process without a crash. A failed send or commit aborts the MSMQ transaction exactly like a real failure (the message is redelivered and counted in `message_attempts`); the delay widens the window between the two commits for race tests. A bad value is a configuration error naming the key (exit code 3). Used by `tests/integration/test_ecosystem.py`.

**Planted defects (`[defects]`, `CLAIMSVC_DEFECTS`):** deliberate bugs a test platform switches on to prove its tests catch them. All are off by default. `[defects] enabled = a,b` in `config.ini` or the `CLAIMSVC_DEFECTS` environment variable (comma-separated; the variable, when set, replaces the setting) switches them on; an unknown name is a configuration error (exit code 3) that lists the known ones, and `hcqtool defects` prints them as JSON. A service with defects on logs a warning at start. Each is caught by a test in `tests/integration/test_business_rules.py` marked `catches(<defect>)`; `tools/defect_matrix.py` proves the tests pass with none on and each defect makes its test fail.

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

**Windows services:**

| Service name | Display name | Executable |
|---|---|---|
| `HarborClaimFileIngest` (step 13) | Harbor Claim File Ingest | `ClaimFileIngestSvc.exe` |
| `HarborClaimIntake` | Harbor Claim Intake | `ClaimIntakeSvc.exe` |
| `HarborClaimValidator` | Harbor Claim Validator | `ClaimValidatorSvc.exe` |
| `HarborClaimAdjudicator` | Harbor Claim Adjudicator | `ClaimAdjudicatorSvc.exe` |

**Recovery:** `--install` sets the SCM failure actions: restart after 5 s, again after 5 s, then every 30 s; the failure count resets after a day; an exit with a non-zero code counts as a failure, not only a crash. A stop requested through the SCM exits with 0 and is not restarted.

**Accounts:** LocalSystem by default. `Install-Services.ps1 -Account Virtual` runs each service as its own virtual account `NT SERVICE\<service name>` (no password) with only what it uses: read and execute on the executables' folder, modify on the data folder, receive and peek on its own input queue, send on its output queues (the table is in `HarborClaimServices.ps1`).

`Start-All.ps1` starts File Ingest **last** and `Stop-All.ps1` stops it **first**, like the other "front door" services, so files are never turned into messages while Intake is down. (If Intake is down anyway, the claims just wait on `harbor.claims.intake`.)

**Deployment scripts (`scripts`, PowerShell, run as admin):**

| Script | What it does |
|---|---|
| `Setup-Msmq.ps1` | Enables the MSMQ feature (if needed) and creates the 5 transactional queues |
| `Setup-Db.ps1` | Creates `claims.db` from `schema.sql` and `seed.sql`, rebuilds `claims.baseline.db`, and grants the current user (or `-GrantTo`) inheritable Modify access to the data folder. In WAL mode every reader and writer needs write access to `claims.db-wal` / `-shm`, and the services (LocalSystem) often create those files; without the grant they are read-only to test tools and the API |
| `Install-Services.ps1` | Registers the 4 services and the Event Log sources (`-BinDir` picks the executables; services not built yet are skipped; `-Start` also starts them), then lets the installing account start, stop and query these 4 services without admin rights, for test tools (`-GrantControlTo <account>` for another account, `-NoGrant` for none) |
| `Grant-ServiceControl.ps1` | The same grant for services that are already installed, without reinstalling them |
| `Uninstall-Services.ps1` | Removes the services |
| `Start-All.ps1` / `Stop-All.ps1` | Starts all services last stage first, or stops them front door first |
| `HarborClaimServices.ps1` | Shared service table for the scripts above (dot-sourced) |

**Build:** CMake + MSVC (Visual Studio Build Tools 2026). SQLite is compiled in from the amalgamation (`sqlite3.c`); MSMQ links to `mqrt.lib`.

---

## 12. Test Hooks – What Black-Box Tests Can Check

| Service / layer | Inputs a test controls | What it can check |
|---|---|---|
| **Intake** | Raw bytes on `harbor.claims.intake` | `claims` row RECEIVED; `ClaimReceived` on `harbor.claims.validate` with the same correlation ID and normalized fields; bad envelope or fields → `harbor.claims.error` + `error_log`, no claim row; duplicate submission → no second forward |
| **Validator** | `ClaimReceived` on `harbor.claims.validate` (with Intake stopped, to isolate it), plus reference data | Each rule V001–V008 → the correct status, code and reason; valid → `ClaimValidated` with the right enrichment; rejected → `ClaimResult` REJECTED |
| **Adjudicator** | `ClaimValidated` on `harbor.claims.adjudicate`, plus deductible and fee setup | `adjudications` amounts match the formula; the invariant `allowed = paid + patient_resp` holds; deductible decremented exactly once; `ClaimResult` matches the DB |
| **File ingest** (step 13) | 837 files dropped in `edi\inbox\` (built by the test's own generator, written from §6.4.1, never from the C++ code) | Each `F0xx` → file in `rejected\`, ack lists the error, **nothing** on `harbor.claims.intake`; each `C0xx` → `PARTIAL`, only the good claims sent; the exact `ClaimSubmit` bytes per §6.4.1 mapping (read from `harbor.claims.intake` with Intake stopped); same file twice → `F009`; a changed file under a used `ISA13` → `F010`; a regenerated file with claims already sent → `C009`, `REJECTED` when all are; a slowly written file is not read early; crash hook → no lost or doubled claims; good file end to end → claims `ADJUDICATED`, business-invalid claims (V001–V008) pass the gate and end `REJECTED` |
| **Pipeline** | `ClaimSubmit` on `harbor.claims.intake` | The final state in DB + `harbor.claims.result`; event timeline order; end-to-end latency SLA |
| **Resilience** | Service stop, start and kill; DB lock; fault-injection hooks | No message loss; no duplicates; poison messages → `harbor.claims.error` after 3 attempts; queue drains after restart |
| **Ordering** | Messages that overtake their claim, stale copies replayed in reverse after the claim finished, a shuffled stream with duplicates, one patient's claims arriving newest first | Early messages refused (`UNKNOWN_CLAIM`, `BAD_STATE`) and the claim still flows; replays change nothing but a `DUPLICATE_SUBMISSION` event and a re-published, identical result; every claim stored and paid once; the deductible used in arrival order |
| **Concurrency** | Parallel MSMQ senders; the same claim from many senders; MSMQ, `POST /api/claims` and an 837 file at the same moment; heavy API reads during a burst | Nothing lost or repeated; one row and one payment per claim ID; every result agrees with the database; each patient's deductible went down by exactly what their adjudications used; API reads never fail |
| **Message lifetime** | `ClaimSubmit` with a lifetime (and dead-letter request) while Intake is down or running | An expired claim never enters the pipeline and waits on the dead-letter queue unchanged; one received in time is processed normally; no message the services send has a lifetime |
| **Competing consumers** (marker `scale`, opt-in) | A second instance of each message-loop service (`--instance 2`) | Each claim processed once, both instances take part, events stay attributed to the service; the same claim raced by two Intakes is stored once |
| **Operations** | Install, start, stop, kill; MSMQ stopped or killed; a suspended process; virtual accounts | Registration (start type, dependency on MSMQ, account, recovery actions); SCM state; a killed service restarted by the SCM with nothing lost, one stopped on purpose left stopped; an MSMQ restart or crash loses nothing; a hung service reported stale by the API and fresh again when it resumes; idle heartbeats stay fresh; Event Log entries; log files; everything works under the virtual accounts |
| **API** | HTTP | Contract and schema; values match the DB and queues |
| **UI** | Playwright | Dashboard, claims list, detail timeline and errors view reflect what the services did |
| **Performance** | Burst of N messages; a steady Locust load through the API | Throughput and queue drain time; service memory and handle counts stable |

**Isolating one service:** stop the services on either side, inject the input message directly into the target service's queue, and read its output queue before anything else consumes it.

---

## 13. Repository Layout

```
claims-services/
├─ DESIGN.md                          # this document
├─ services/
│  ├─ CMakeLists.txt  coverage-thresholds.json
│  ├─ common/                         # service host, MSMQ wrapper, SQLite wrapper,
│  │                                  # messages.h (packed structs), config, logging
│  ├─ intake/                         # ClaimIntakeSvc
│  ├─ validator/                      # ClaimValidatorSvc
│  ├─ adjudicator/                    # ClaimAdjudicatorSvc
│  ├─ file_ingest/                    # ClaimFileIngestSvc: X12 tokenizer, 837P reader, ack writer (step 13)
│  ├─ tools/                          # hcqtool (queue tool), hc_host_probe (service host test probe)
│  ├─ tests/                          # GoogleTest: unit (label unit) and MSMQ (label msmq)
│  └─ third_party/sqlite/             # sqlite3.c / sqlite3.h amalgamation
├─ db/  schema.sql  seed.sql
├─ config/config.ini                  # template, copied to C:\ProgramData\HarborClaims by Setup-Db.ps1
├─ api/                               # FastAPI monitoring API (package claimsapi) and its tests
├─ ui/                                # Angular 20 app (monitoring pages)
├─ tests/  unit/  integration/        # white-box pytest: schema, seed, scripts, executables, MSMQ interop
├─ scripts/                           # Setup-Msmq.ps1, Setup-Db.ps1, Build-Services.ps1, Install-Services.ps1 ...
├─ input-files/                       # sample 837 files (byte-exact)
├─ container/  Dockerfile  entrypoint.ps1   # Windows container image (§15, step 11)
└─ docker-compose.yml  .dockerignore  # `docker compose up` builds from dist\ (not in git: Build-Dist.ps1 output)
```

> **DB reset for black-box tests:** a test that may not read `schema.sql`/`seed.sql` can restore reference data from `claims.baseline.db` (schema + seed only), which `Setup-Db.ps1` writes, and empty the transactional tables between tests.

---

## 14. Implementation Plan & Build Order

> This section records how the system was originally built, step by step. The test harness, performance and reporting work it mentions belonged to the test platform and is out of scope for this repository.

### 14.1 Approach

1. **Build from the inside out.** Message contracts and shared C++ plumbing come first, then each service in pipeline order, then the API, then the UI. Each layer depends only on layers that already work.
2. **Every step ends with something runnable.** No step is "done" until it can be shown working on a developer machine: manually first (console mode, `sqlite3`, PowerShell queue peek), then automatically by the harness.
3. **Build the harness alongside the AUT.** Each service gets its black-box tests as soon as it exists, so later steps have regression cover.
4. **The spec is the source of truth.** This document (especially the binary contracts in §4) is the shared reference. The C++ `messages.h` and the Python `harness/messages/` are written independently from it, so if either side drifts from the spec, the tests catch it.
5. **Debug in console mode, verify as a service.** Every service runs with `--console` during development. Running as a real Windows service under the SCM is verified at the end of each service step.

### 14.2 Prerequisites (one-time, per developer machine)

| Item | Status on reference machine | Action |
|---|---|---|
| Visual Studio Build Tools 2026 (C++ workload) | Installed | Build from the "Developer PowerShell for VS" so `cl` and `cmake` are on PATH |
| CMake | Comes with VS Build Tools | Verify `cmake --version` in the Developer PowerShell |
| MSMQ | Installed and running | If missing, elevated PowerShell: `Enable-WindowsOptionalFeature -Online -FeatureName MSMQ-Server -All` |
| Python 3.12 (64-bit) | Installed | `pip install -e harness[dev]` and `pip install -e api` (creates virtual environments) |
| Node.js | v24 installed | – |
| Angular CLI 20 | Installed (optional: `ui` runs its own copy through `npm run`) | `npm i -g @angular/cli@20` |
| Playwright browsers | Installed (`Run-Tests.ps1` installs Chromium on first use) | `python -m playwright install chromium` |
| SQLite CLI | Installed | Optional; used to inspect the database by hand |
| Admin rights | Required | For installing services, Event Log sources and MSMQ |
| Docker Desktop in **Windows containers** mode, with Hyper-V and Containers features | Installed, currently Linux mode | See §15.7 |

### 14.3 Build steps

| Step | Deliverable | Depends on | Exit criteria (demo / tests) |
|---|---|---|---|
| **0. Repo & environment** | Folder layout (§13), `.gitignore`, `git init`, root README, prerequisite check script `scripts/Check-Prereqs.ps1` | – | The script reports all prerequisites green |
| **1. Infrastructure scripts** | `Setup-Msmq.ps1` (creates 5 transactional queues), `schema.sql`, `seed.sql`, `Setup-Db.ps1` | 0 | Queues visible in Computer Management; `claims.db` created with seed rows; scripts can be re-run safely |
| **2. C++ common library** | `messages.h` (packed structs + `static_assert` on sizes), `ClaimStore` DB abstraction (SQLite implementation; keeps §15 Option B open), static CRT `/MT`, MSMQ wrapper (open/send/receive/transaction), SQLite wrapper (WAL, busy timeout, prepared statements), config loader, file and Event Log logger, service host (`--console`/`--install`/`--uninstall`, SCM stop handling), heartbeat writer | 1 | Builds with CMake; struct sizes match §4 (56 / 85 / 103 / 68 bytes); a small console tool can send and receive a raw message on a test queue |
| **3. Harness foundation** | `pyproject.toml`, config, `wait_until`, drivers: MSMQ (pywin32), SQLite, Service (SCM, kill, Event Log); `messages/` ctypes structs written from §4; DB reset fixture; Allure | 1 | Harness smoke tests pass: queue send/peek/purge round trip, DB query, struct sizes match §4 |
| **4. ClaimIntakeSvc** | Intake service (§6.1) | 2 | Manual: submit a claim and see the RECEIVED row plus a message on `harbor.claims.validate`. **Harness:** happy path, BAD_ENVELOPE, BAD_FIELDS, duplicate submission, redelivery while still RECEIVED, runs under the SCM |
| **5. ClaimValidatorSvc** | Validator service (§6.2) | 4 | **Harness:** each rule V001–V008 (parametrized), enrichment fields, REJECTED → `harbor.claims.result`, idempotency; isolated by stopping Intake |
| **6. ClaimAdjudicatorSvc** | Adjudicator service (§6.3) | 5 | **Harness:** formula tests (table-driven, including SELF payer, deductible exhausted, rounding), invariant `allowed = paid + patient_resp`, deductible applied exactly once, full pipeline end-to-end |
| **7. Resilience & poison handling** | Retry/backoff, `message_attempts`, MAX_RETRIES → `harbor.claims.error`, fault-injection test hooks (§11), graceful stop | 6 | **Harness:** stop/start drain, kill mid-flow (no loss, no duplicates), crash after DB commit (deductible applied once), poison message after 3 attempts |
| **8. FastAPI monitoring API** | Endpoints in §8, including queue peek decoding and `POST /api/claims` | 6 (7 for the error data) | OpenAPI docs at `/docs`. **Harness API tests:** schema validation, values match the DB and queues, demo submit flows end to end |
| **9. Angular 20 UI** | Dashboard, Claims, Claim detail, Queues, Errors, Submit (§9), with `data-testid` everywhere | 8 | Manual demo of all §10 scenarios in the UI. **Harness Playwright E2E:** dashboard reflects a stopped service and growing queue, claim timeline, errors view |
| **10. Performance & reporting** | Locust/burst test, Allure report generation, `Run-All.ps1` (build → setup → install → start → test → report) | 9 | One command runs the whole suite and produces the Allure report; baseline throughput recorded |
| **11. Windows container packaging** | Delivered as **11a** (packaging): `scripts/Build-Dist.ps1` (C++ `/MT` release build in `build\Dist` + production `ng build` + API, scripts, schema and config into `dist\`), `container/Dockerfile`, `container/entrypoint.ps1`, `docker-compose.yml`, `.dockerignore`, `Setup-Msmq.ps1 -GrantRemote`; and **11b** (testing): harness `--target=container` drivers and the container-only tests (§15.6) | 10, 13 | 11a: `docker compose up` brings up the whole AUT (four services, MSMQ, SQLite, API + UI); UI at `http://localhost:8740`. 11b: **the full harness suite passes with `--target=container`**; container restart, cold start, graceful stop and remote MSMQ tests pass |
| **12. CI (optional)** | Pipeline for a self-hosted Windows agent with MSMQ and Windows containers | 11 | The pipeline builds the image and runs the full suite against the container on push |
| **13. EDI file ingestion** (built before 11) | `ClaimFileIngestSvc` (§6.4): folder polling, X12 837P subset reader, file and claim checks `F001`–`F010` / `C001`–`C009`, ack files, `ingest_files` / `ingest_claims` tables, `[file_ingest]` config, `crash_after_queue_commit` hook; scripts (`Install-Services`, `Start-All`, `Stop-All`, `Run-All`) know the 4th service. **API:** `GET /api/files`, `GET /api/files/{file_id}` (with per-claim outcomes), file counts in `GET /api/stats` (received / accepted / partial / rejected, today and all), the 4th service in `GET /api/services`, demo-only `POST /api/files` (uploads into the inbox). **UI:** a Files page (list with status chips, detail with the ack and links to the claims) and an upload on it; on the dashboard a File Ingest service tile and a "Files" KPI row (received / accepted / partial / rejected today) | 10 | Manual: drop the §6.4.1 example file and watch `CLM-000123` reach ADJUDICATED; drop a broken file and read why in its ack. **C++ unit tests:** tokenizer (delimiters from `ISA`, CR/LF), every `F`/`C` code, amount parsing to cents, ICD dot, UUID v5, `FileIngestor` on real temporary folders (in-memory database, recording sink) including both crash points. **Harness:** the File ingest row in §12, under the SCM. Delivered as 13a (service + harness) and 13b (API + UI) |

**Order of dependencies:**

```
0 ─► 1 ─┬─► 2 ─► 4 ─► 5 ─► 6 ─┬─► 7
        │                     └─► 8 ─► 9 ─► 10 ─► 13 ─► 11 ─► 12
        └─► 3 (harness grows with every step from 4 onward)
```

Step 13 was added after step 10; it keeps its number so the existing references to steps 11 and 12 (and §15) stay valid.

### 14.4 Definition of done (applies to every step)

- [ ] Builds cleanly from a fresh clone, following the README steps.
- [ ] Behavior matches this document. Any deviation is fixed in the code **or** written into this document first.
- [ ] Black-box harness tests exist for the new behavior and pass against the installed service, not just console mode.
- [ ] Unit tests cover every new class or script (C++: GoogleTest via `ctest`; Python and SQL: `tests/unit`), and integration tests cover its use of real MSMQ, SQLite and the SCM (`tests/integration`). `Run-Tests.ps1` and the CI workflow are green.
- [ ] No harness code imports or reads AUT source code.
- [ ] Logs and `claim_events` make the behavior understandable without a debugger.
- [ ] Setup scripts can be re-run safely.

### 14.5 Risks during the build

| Risk | Mitigation |
|---|---|
| Body type of messages sent by C++ with MSMQ differs from what COM/pywin32 expects | **Happened in step 2, now resolved.** `VT_UI1\|VT_VECTOR` could not be read through COM, so the services send `VT_ARRAY\|VT_UI1` (§3). `tests/integration/test_msmq_interop.py` proves the round trip both ways (C++ → Python and Python → C++) on every run |
| Struct packing or size drift between C++ and Python | `static_assert(sizeof(...))` in C++; size assertions in the harness; golden byte fixtures |
| SQLite "database is locked" with 3 writers plus API readers | WAL mode, `busy_timeout`, short transactions, read-only connection for the API; covered by the load test in step 10 |
| Admin rights needed for services and MSMQ | Document clearly; scripts check for elevation and fail with a clear message |
| Polling makes UI tests flaky | Playwright auto-waiting assertions (`expect(...).to_have_text`) with timeouts; never fixed sleeps |

---

## 15. Containerized Deployment (Windows Containers)

**Requirement:** the AUT must be deployable as **Docker containers running Windows**, with the C++ Windows Services (and MSMQ) running inside the container.

### 15.1 Feasibility summary

| Question | Answer | Notes |
|---|---|---|
| Windows containers on a Windows 11 Enterprise developer machine? | **Yes** | Docker Desktop must be switched to **Windows containers** mode, with the Windows features **Hyper-V** and **Containers** enabled. Client Windows uses **Hyper-V isolation**. Docker Desktop runs Linux *or* Windows containers, not both at once. |
| Base image | `mcr.microsoft.com/windows/servercore:ltsc2022` | **Nano Server can't be used.** It has no MSMQ and no full Service Control Manager. Expect a large first pull (several GB). |
| MSMQ inside a container? | **Yes** (Server Core, ltsc2019 and later) | Workgroup mode only (no Active Directory integration), so **private queues only**. That matches this design. Local transactional queues are fully supported. |
| Windows Services inside a container? | **Yes** | Server Core has the SCM. The container's entrypoint installs and starts the services and keeps the container alive. |
| Remote MSMQ (host ↔ container, container ↔ container)? | **Yes, with configuration** | Use `DIRECT=TCP:<ip>\private$\<queue>` format names; set the `IgnoreOSNameValidation=1` registry value; grant queue permissions to remote senders (workgroup = anonymous). Open ports 1801 (send) and 135/2101/2103/2105 (RPC for remote peek/receive). |
| SQLite inside a container? | **Yes, inside ONE container only** | SQLite is a local-file database. **Never share one SQLite file across containers** through a volume: WAL locking and shared memory don't work reliably across container (Hyper-V VM) boundaries and the file would get corrupted. |
| Angular UI and FastAPI? | **Yes** | The FastAPI app serves the built Angular files, so no separate web server container is needed. Both need local MSMQ and SCM access, so they run in the same container as the services. |

### 15.2 Deployment topologies

#### Option A – "Appliance" container (recommended for this PoC)

One Windows container holds everything. This matches how legacy systems like Harbor's are typically deployed: several services plus MSMQ on one Windows server.

```
 ┌──────────────── Host: Windows 11 (Docker Desktop, Windows containers) ─────────────────┐
 │                                                                                          │
 │   ┌───────────── Container: harbor-claims (servercore:ltsc2022) ──────────────┐         │
 │   │  MSMQ service  ── private$\harbor.claims.intake / validate / adjudicate /        │         │
 │   │                   result / error                                          │         │
 │   │  HarborClaimFileIngest HarborClaimIntake HarborClaimValidator HarborClaimAdjudicator (svcs)│         │
 │   │  C:\ProgramData\HarborClaims ───► volume: claims.db, config.ini, logs,    │         │
 │   │                                    edi\inbox|processing|archive|rejected   │         │
 │   │  FastAPI :8000, serving the built Angular UI (--ui-dir / CLAIMSAPI_UI_DIR)      │         │
 │   │  entrypoint.ps1 (start MSMQ → create queues → init DB → install/start svcs  │         │
 │   │                  → run API → stream logs to stdout)                         │         │
 │   └──────────▲───────────────────▲────────────────────────▲───────────────────┘         │
 │              │ MSMQ DIRECT=TCP    │ docker exec            │ http://localhost:8740        │
 │   ┌──────────┴───────────────────┴────────────────────────┴─────────┐                   │
 │   │  Test tools (on the host)                                        │                   │
 │   └──────────────────────────────────────────────────────────────────┘                   │
 └──────────────────────────────────────────────────────────────────────────────────────────┘
```

#### Option B – One container per service (future)

Each service runs in its own container. Each container hosts its own MSMQ and owns its **input** queue. Services send to the next service's queue remotely (`DIRECT=TCP:<peer>\private$\harbor.claims.validate`), using MSMQ's store-and-forward outgoing queues, so messages are kept durably while a peer is down.

This option needs changes before it can work:

| Change | Why |
|---|---|
| **Networked database** (e.g. SQL Server on the host or a VM) instead of SQLite | SQLite can't be shared between containers (§15.1). Microsoft no longer publishes SQL Server *Windows* container images. |
| A `ClaimStore` abstraction in the C++ common library (SQLite and ODBC implementations) | The database can then be swapped without touching service logic. **We build this abstraction from day one** so Option B stays possible. |
| Monitoring API relies on heartbeats plus a small health endpoint per container | The API can't query a remote container's SCM. |

**Decision:** build and test **Option A**. Keep Option B possible through the `ClaimStore` abstraction and configurable queue format names.

### 15.3 Image build

The C++ binaries and the Angular bundle are **built on the host** and copied into the image. Installing the Visual Studio Build Tools inside a Windows image would make it very large and slow to build. The C++ services are compiled with the static C runtime (`/MT`, set in `services/CMakeLists.txt`), so the image doesn't need the VC++ redistributable.

**Payload (step 11a):** `scripts\Build-Dist.ps1` (no admin rights) collects everything the image needs in `dist\`:

| `dist\` | Contents | Into the image at |
|---|---|---|
| `services\` | The four service executables and the tools (`hcqtool`, `hc_host_probe`): Release, `/MT`, no tests, built in `services\build\Dist` (never `build\Release`, which installed services run from) | `C:\Harbor\bin` |
| `ui\` | The production Angular build (`index.html` at the top), built into its own output folder so a running UI is not disturbed | `C:\Harbor\ui` |
| `api\` | `pyproject.toml` and the `claimsapi` package only (no tests or caches); `pip install`ed in the image | `C:\Harbor\api` |
| `db\`, `scripts\`, `config\` | `schema.sql` / `seed.sql`, the setup and service scripts, the `config.ini` template | `C:\Harbor\db`, `\scripts`, `\config` |
| `build-info.json` | Commit, time, which parts were rebuilt | – |

`-SkipCpp` / `-SkipUi` keep the last build of that part; `-Clean` forces a full C++ rebuild. The build context is `dist\` plus `container\` only (`.dockerignore`).

**Python in the image:** the official python.org installer, version pinned by `ARG PYTHON_VERSION` (3.12.10), downloaded at build time and installed only if its Authenticode signature is valid and from the Python Software Foundation; installed to `C:\Python312` (`HC_PYTHON_HOME`). The entrypoint puts it on `PATH` for the setup scripts.

The real file is `container/Dockerfile`; in outline:

```dockerfile
# escape=`
FROM mcr.microsoft.com/windows/servercore:ltsc2022
SHELL ["powershell", "-NoProfile", "-Command", "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue';"]

# 1. MSMQ (workgroup mode) + allow addressing by IP/alias from host and other containers
RUN Enable-WindowsOptionalFeature -Online -FeatureName MSMQ-Server -All -NoRestart | Out-Null; `
    New-Item -Path HKLM:\SOFTWARE\Microsoft\MSMQ\Parameters -Force | Out-Null; `
    New-ItemProperty -Path HKLM:\SOFTWARE\Microsoft\MSMQ\Parameters -Name IgnoreOSNameValidation `
        -Value 1 -PropertyType DWord -Force | Out-Null

# 2. Python for the monitoring API: python.org installer, pinned, signature checked
ARG PYTHON_VERSION=3.12.10
ENV HC_PYTHON_HOME=C:\Python312
RUN <download python-$PYTHON_VERSION-amd64.exe; require a valid PSF Authenticode signature;
     install quietly to $HC_PYTHON_HOME>

# 3. Application payload (scripts\Build-Dist.ps1 -> dist\)
ENV HARBOR_HOME=C:\Harbor
COPY dist/services/ C:/Harbor/bin/
COPY dist/ui/       C:/Harbor/ui/
COPY dist/api/      C:/Harbor/api/
COPY dist/db/       C:/Harbor/db/
COPY dist/scripts/  C:/Harbor/scripts/
COPY dist/config/   C:/Harbor/config/
COPY container/entrypoint.ps1 C:/Harbor/
RUN python -m pip install C:\Harbor\api

VOLUME C:/ProgramData/HarborClaims
EXPOSE 8000 1801 135 2101 2103 2105
ENTRYPOINT ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "C:\\Harbor\\entrypoint.ps1"]
```

> Not yet verified by a real image build (step 11a was written while the reference machine's Docker was in Linux mode): the MSMQ feature name `MSMQ-Server` inside `servercore:ltsc2022`, the installer's signature subject, and remote MSMQ from the host. The first `docker compose build` confirms them (§15.7).

### 15.4 Container entrypoint behavior (`container/entrypoint.ps1`)

1. **Start MSMQ** (`Start-Service MSMQ`) and wait until it's running.
2. **Create queues.** Run `Setup-Msmq.ps1 -GrantRemote` (safe to re-run): create the 5 transactional queues, and grant *Everyone* and *ANONYMOUS LOGON* the send/peek/receive rights remote test tools need (`-GrantRemote` is container-only; the host setup does not use it).
3. **Initialize the database** with `Setup-Db.ps1 -DataDir C:\ProgramData\HarborClaims`, but **only if `claims.db` doesn't exist**. The database lives on a volume and survives container re-creation. Setup-Db also copies the `config.ini` template there on first start.
4. **Install and start the four services** from `C:\Harbor\bin`: `Install-Services.ps1 -BinDir C:\Harbor\bin` (re-registers them on every start, since a re-created container has none), then `Start-All.ps1`, which starts them last stage first and `HarborClaimFileIngest` **last** (§11). The File Ingest service creates the `edi\` folders on the volume when it starts.
5. **Start the API** (`python -m claimsapi`, `CLAIMSAPI_HOST=0.0.0.0`, `CLAIMSAPI_PORT=8000`), which also serves the UI from `C:\Harbor\ui` (`CLAIMSAPI_UI_DIR`) and reads `C:\ProgramData\HarborClaims\config.ini` (`CLAIMSAPI_CONFIG`).
6. **Supervise:**
   - Copy new lines of the service log files to stdout, prefixed with the log name, so `docker logs` shows them.
   - The container exits **only** if the API process dies or the container is stopped.
   - A stopped Windows service does **not** stop the container, because resilience tests stop services on purpose.
7. **Graceful shutdown:** on the way out the entrypoint runs `Stop-All.ps1` (File Ingest first), and the services also get `SERVICE_CONTROL_SHUTDOWN` from Windows; each finishes its current message. `stop_grace_period: 30s` gives them the time.

**Durability notes:**

- MSMQ messages are stored in the container's file system (`C:\Windows\System32\msmq\storage`). They **survive a container restart** but **not removal/re-creation**, which is fine for a test environment.
- The database, config, logs and EDI files are on the volume and survive both.

### 15.5 Compose file and networking

```yaml
# docker-compose.yml  (Docker Desktop in Windows containers mode)
name: harbor-claims          # project name (otherwise the folder name names the network)
services:
  claims:
    image: harbor/claims-services:dev
    build:
      context: .
      dockerfile: container/Dockerfile
    container_name: harbor-claims
    hostname: harbor-claims
    isolation: hyperv            # 'process' is possible on Windows Server hosts with a matching OS build
    ports:
      - "${HC_UI_PORT:-8740}:8000"   # UI + API on http://localhost:8740
    volumes:
      - ./.data:C:/ProgramData/HarborClaims
    stop_grace_period: 30s
networks:
  default:
    driver: nat
```

**Host port:** `HC_UI_PORT` picks another host port (`HC_UI_PORT=8741 docker compose up -d`) when 8740 is taken, for example by a UI started with `Start-UI.ps1`.

**Bring it up:** `scripts\Build-Dist.ps1`, then `docker compose up -d --build`; `docker compose logs -f` shows the entrypoint and the service logs; `docker compose down` stops it (the data in `.\.data` stays).

**How the host reaches the container:**

| Channel | How |
|---|---|
| **UI and API** | `http://localhost:8740` (published port) |
| **MSMQ** | The host can reach the container's NAT IP directly; get it with `docker inspect -f "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}" harbor-claims`. Test tools address queues as `DIRECT=TCP:<container-ip>\private$\harbor.claims.intake`. Sending from the host requires MSMQ enabled on the host, which is already a prerequisite. |
| **Service control, Event Log, DB reads** | `docker exec harbor-claims ...` |

### 15.7 Host prerequisites for containers

| Item | Status on reference machine | Action |
|---|---|---|
| Docker Desktop | Installed (engine 29.8), currently in **Linux** mode (its backend then also holds port 8000) | Tray icon → **Switch to Windows containers…** |
| Windows features Hyper-V and Containers | Unknown | Elevated: `Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V,Containers -All` (reboot) |
| Disk space | – | Allow at least 15 GB for Windows base images and layers |
| MSMQ on host | Needed for test tools on the host to send remotely | Same command as §14.2 |
