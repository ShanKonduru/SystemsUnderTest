-- Harbor Mutual Claims - claims database schema (DESIGN.md section 5)
--
-- Conventions
--   * Dates are TEXT 'YYYYMMDD' (same as the message format), so they compare as strings.
--   * Timestamps (*_utc) are INTEGER epoch milliseconds, UTC.
--   * Money is INTEGER cents. Percentages are INTEGER basis points (2000 = 20.00%).
--
-- Safe to re-run: every object uses IF NOT EXISTS.
-- journal_mode=WAL is stored in the file. foreign_keys and busy_timeout are
-- per-connection, so every service and the API must set them when they connect.

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- 5.1 Reference data (seeded, read by the services)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS payer_plans (
    plan_code        TEXT    PRIMARY KEY,
    payer_code       TEXT    NOT NULL,
    coinsurance_bps  INTEGER NOT NULL CHECK (coinsurance_bps BETWEEN 0 AND 10000),
    copay_cents      INTEGER NOT NULL CHECK (copay_cents >= 0)
);

CREATE TABLE IF NOT EXISTS patients (
    patient_id                  TEXT    PRIMARY KEY,
    name                        TEXT    NOT NULL,
    dob                         TEXT    NOT NULL,           -- YYYYMMDD
    payer_code                  TEXT    NOT NULL,
    plan_code                   TEXT    NOT NULL REFERENCES payer_plans (plan_code),
    coverage_start              TEXT    NOT NULL,           -- YYYYMMDD, inclusive
    coverage_end                TEXT    NOT NULL,           -- YYYYMMDD, inclusive
    deductible_remaining_cents  INTEGER NOT NULL CHECK (deductible_remaining_cents >= 0)
);

CREATE TABLE IF NOT EXISTS providers (
    npi     TEXT    PRIMARY KEY,
    name    TEXT    NOT NULL,
    active  INTEGER NOT NULL CHECK (active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS fee_schedule (
    payer_code            TEXT    NOT NULL,
    cpt_code              TEXT    NOT NULL,
    allowed_amount_cents  INTEGER NOT NULL CHECK (allowed_amount_cents > 0),
    PRIMARY KEY (payer_code, cpt_code)
);

-- ---------------------------------------------------------------------------
-- 5.2 Transactional data (written by the services)
-- ---------------------------------------------------------------------------

-- No foreign keys to patients/providers: Intake stores the claim before the
-- Validator checks that the patient and provider exist (rules V002, V004).
CREATE TABLE IF NOT EXISTS claims (
    claim_id             TEXT    PRIMARY KEY,
    correlation_id       TEXT    NOT NULL,
    patient_id           TEXT    NOT NULL,
    provider_npi         TEXT    NOT NULL,
    payer_code           TEXT    NOT NULL,
    plan_code            TEXT,                              -- set by the Validator
    service_date         TEXT    NOT NULL,                  -- YYYYMMDD
    cpt_code             TEXT    NOT NULL,
    icd10_code           TEXT    NOT NULL,
    units                INTEGER NOT NULL CHECK (units >= 1),
    billed_amount_cents  INTEGER NOT NULL,
    status               TEXT    NOT NULL
                         CHECK (status IN ('RECEIVED', 'VALIDATED', 'REJECTED', 'ADJUDICATED', 'ERROR')),
    reject_code          TEXT,
    reject_reason        TEXT,
    received_utc         INTEGER NOT NULL,
    validated_utc        INTEGER,
    adjudicated_utc      INTEGER,
    updated_utc          INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_claims_status       ON claims (status);
CREATE INDEX IF NOT EXISTS ix_claims_received_utc ON claims (received_utc);
-- Rule V008 (duplicate service) lookup
CREATE INDEX IF NOT EXISTS ix_claims_dup_service
    ON claims (patient_id, provider_npi, cpt_code, service_date, status);

CREATE TABLE IF NOT EXISTS adjudications (
    claim_id            TEXT    PRIMARY KEY REFERENCES claims (claim_id),
    allowed_cents       INTEGER NOT NULL,
    copay_cents         INTEGER NOT NULL,
    deductible_cents    INTEGER NOT NULL,
    coinsurance_cents   INTEGER NOT NULL,
    paid_cents          INTEGER NOT NULL,
    patient_resp_cents  INTEGER NOT NULL,
    adjudicated_utc     INTEGER NOT NULL,
    CHECK (allowed_cents = paid_cents + patient_resp_cents),
    CHECK (patient_resp_cents = copay_cents + deductible_cents + coinsurance_cents)
);

CREATE TABLE IF NOT EXISTS claim_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id        TEXT    NOT NULL,
    correlation_id  TEXT    NOT NULL,
    service         TEXT    NOT NULL,                       -- Intake / Validator / Adjudicator
    event_type      TEXT    NOT NULL
                    CHECK (event_type IN ('RECEIVED', 'DUPLICATE_SUBMISSION', 'FORWARDED', 'VALIDATED',
                                          'REJECTED', 'ADJUDICATED', 'RESULT_PUBLISHED', 'RETRY', 'ERROR')),
    detail          TEXT,
    event_utc       INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_claim_events_claim ON claim_events (claim_id, id);

CREATE TABLE IF NOT EXISTS error_log (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    service          TEXT    NOT NULL,
    queue            TEXT    NOT NULL,
    msmq_message_id  TEXT,
    error_code       TEXT    NOT NULL,                      -- BAD_ENVELOPE / BAD_FIELDS / MAX_RETRIES / ...
    detail           TEXT,
    raw_body         BLOB,
    created_utc      INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_error_log_service ON error_log (service, created_utc);

CREATE TABLE IF NOT EXISTS message_attempts (
    msmq_message_id  TEXT    PRIMARY KEY,
    service          TEXT    NOT NULL,
    attempts         INTEGER NOT NULL DEFAULT 0,
    last_error       TEXT,
    updated_utc      INTEGER NOT NULL
);

-- ---------------------------------------------------------------------------
-- File ingestion (section 6.4, step 13): written by ClaimFileIngestSvc only
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_files (
    file_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    original_name        TEXT    NOT NULL,
    stored_name          TEXT    NOT NULL UNIQUE,          -- <UTC yyyyMMddTHHmmssfff>_<original name>
    sha256               TEXT    NOT NULL,                 -- lower-case hex
    size_bytes           INTEGER NOT NULL CHECK (size_bytes >= 0),
    interchange_control  TEXT,                             -- ISA13
    status               TEXT    NOT NULL
                         CHECK (status IN ('PROCESSING', 'ACCEPTED', 'PARTIAL', 'REJECTED')),
    error_code           TEXT,                             -- F001-F010, file-level only
    detail               TEXT,
    claims_total         INTEGER NOT NULL DEFAULT 0,
    claims_sent          INTEGER NOT NULL DEFAULT 0,
    claims_rejected      INTEGER NOT NULL DEFAULT 0,
    received_utc         INTEGER NOT NULL,
    completed_utc        INTEGER,
    CHECK (claims_total = claims_sent + claims_rejected),
    CHECK (status <> 'ACCEPTED' OR (claims_sent > 0 AND claims_rejected = 0)),
    CHECK (status <> 'PARTIAL'  OR (claims_sent > 0 AND claims_rejected > 0)),
    CHECK (status <> 'REJECTED' OR claims_sent = 0),
    CHECK ((status = 'PROCESSING') = (completed_utc IS NULL))
);

-- F009 duplicate lookup (F010 reads interchange_control; C009 reads ingest_claims; both tables are small)
CREATE INDEX IF NOT EXISTS ix_ingest_files_sha ON ingest_files (sha256, status);

CREATE TABLE IF NOT EXISTS ingest_claims (
    file_id         INTEGER NOT NULL REFERENCES ingest_files (file_id),
    seq             INTEGER NOT NULL CHECK (seq >= 1),     -- claim number in the file
    claim_id        TEXT    NOT NULL,                      -- CLM01 as in the file (may be blank)
    correlation_id  TEXT,
    outcome         TEXT    NOT NULL CHECK (outcome IN ('SENT', 'REJECTED')),
    error_code      TEXT,                                  -- C001-C009
    detail          TEXT,
    segment_no      INTEGER,                               -- the CLM segment's position in the file
    PRIMARY KEY (file_id, seq),
    CHECK ((outcome = 'SENT') = (correlation_id IS NOT NULL)),
    CHECK ((outcome = 'REJECTED') = (error_code IS NOT NULL))
);

-- The API joins claims to the file they came from.
CREATE INDEX IF NOT EXISTS ix_ingest_claims_correlation ON ingest_claims (correlation_id);

CREATE TABLE IF NOT EXISTS service_heartbeats (
    service_name        TEXT    PRIMARY KEY,
    pid                 INTEGER NOT NULL,
    state               TEXT    NOT NULL,
    version             TEXT    NOT NULL,
    started_utc         INTEGER NOT NULL,
    last_heartbeat_utc  INTEGER NOT NULL,
    messages_processed  INTEGER NOT NULL DEFAULT 0,
    messages_failed     INTEGER NOT NULL DEFAULT 0,
    last_message_utc    INTEGER
);
