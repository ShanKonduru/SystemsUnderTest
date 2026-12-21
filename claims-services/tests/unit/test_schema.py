"""Unit tests for db/schema.sql (DESIGN.md section 5).

Each constraint here is a safety net for a service bug: if a service ever
writes an impossible row, SQLite refuses it instead of storing bad data.
"""
from __future__ import annotations

import sqlite3

import pytest

from conftest import SCHEMA_SQL, SEED_SQL, apply_sql

# Columns exactly as listed in DESIGN.md sections 5.1 and 5.2.
EXPECTED_COLUMNS = {
    "patients": ["patient_id", "name", "dob", "payer_code", "plan_code", "coverage_start",
                 "coverage_end", "deductible_remaining_cents"],
    "providers": ["npi", "name", "active"],
    "payer_plans": ["plan_code", "payer_code", "coinsurance_bps", "copay_cents"],
    "fee_schedule": ["payer_code", "cpt_code", "allowed_amount_cents"],
    "claims": ["claim_id", "correlation_id", "patient_id", "provider_npi", "payer_code", "plan_code",
               "service_date", "cpt_code", "icd10_code", "units", "billed_amount_cents", "status",
               "reject_code", "reject_reason", "received_utc", "validated_utc", "adjudicated_utc",
               "updated_utc"],
    "adjudications": ["claim_id", "allowed_cents", "copay_cents", "deductible_cents",
                      "coinsurance_cents", "paid_cents", "patient_resp_cents", "adjudicated_utc"],
    "claim_events": ["id", "claim_id", "correlation_id", "service", "event_type", "detail", "event_utc"],
    "error_log": ["id", "service", "queue", "msmq_message_id", "error_code", "detail", "raw_body",
                  "created_utc"],
    "message_attempts": ["msmq_message_id", "service", "attempts", "last_error", "updated_utc"],
    "ingest_files": ["file_id", "original_name", "stored_name", "sha256", "size_bytes", "interchange_control",
                     "status", "error_code", "detail", "claims_total", "claims_sent", "claims_rejected",
                     "received_utc", "completed_utc"],
    "ingest_claims": ["file_id", "seq", "claim_id", "correlation_id", "outcome", "error_code", "detail",
                      "segment_no"],
    "service_heartbeats": ["service_name", "pid", "state", "version", "started_utc",
                           "last_heartbeat_utc", "messages_processed", "messages_failed",
                           "last_message_utc"],
}

CLAIM_STATUSES = ["RECEIVED", "VALIDATED", "REJECTED", "ADJUDICATED", "ERROR"]
EVENT_TYPES = ["RECEIVED", "DUPLICATE_SUBMISSION", "FORWARDED", "VALIDATED", "REJECTED",
               "ADJUDICATED", "RESULT_PUBLISHED", "RETRY", "ERROR"]


# --- Structure ----------------------------------------------------------------

@pytest.mark.parametrize("table", sorted(EXPECTED_COLUMNS))
def test_table_has_spec_columns(empty_db, table):
    cols = [r["name"] for r in empty_db.execute(f"PRAGMA table_info({table})")]
    assert cols == EXPECTED_COLUMNS[table]


def test_no_unexpected_tables(empty_db):
    tables = {r["name"] for r in empty_db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
    assert tables == set(EXPECTED_COLUMNS)


def test_v008_duplicate_lookup_is_indexed(empty_db):
    plan = empty_db.execute(
        "EXPLAIN QUERY PLAN SELECT 1 FROM claims WHERE patient_id = ? AND provider_npi = ? "
        "AND cpt_code = ? AND service_date = ? AND status = 'ADJUDICATED'",
        ("P-1001", "1234567893", "99213", "20261105")).fetchall()
    assert any("ix_claims_dup_service" in r["detail"] for r in plan)


def test_schema_and_seed_can_be_reapplied(db):
    apply_sql(db, SCHEMA_SQL, SEED_SQL)  # second time must not raise
    assert db.execute("SELECT COUNT(*) FROM patients").fetchone()[0] == 8


# --- claims -------------------------------------------------------------------

@pytest.mark.parametrize("status", CLAIM_STATUSES)
def test_claim_accepts_every_spec_status(insert_claim, status):
    insert_claim(status=status)


@pytest.mark.parametrize("status", ["", "received", "PENDING", "PAID"])
def test_claim_rejects_unknown_status(insert_claim, status):
    with pytest.raises(sqlite3.IntegrityError):
        insert_claim(status=status)


@pytest.mark.parametrize("units", [0, -1])
def test_claim_rejects_units_below_one(insert_claim, units):
    with pytest.raises(sqlite3.IntegrityError):
        insert_claim(units=units)


def test_claim_id_is_unique(insert_claim):
    """Intake's idempotency check relies on claim_id being the primary key."""
    insert_claim()
    with pytest.raises(sqlite3.IntegrityError):
        insert_claim()


@pytest.mark.parametrize("column", ["correlation_id", "patient_id", "provider_npi", "payer_code",
                                    "service_date", "cpt_code", "icd10_code", "billed_amount_cents",
                                    "received_utc", "updated_utc"])
def test_claim_required_columns(insert_claim, column):
    with pytest.raises(sqlite3.IntegrityError):
        insert_claim(**{column: None})


def test_claim_can_reference_unknown_patient_and_provider(insert_claim):
    """Intake saves claims before validation, so V002/V004 failures must be storable."""
    insert_claim(patient_id="P-NOPE", provider_npi="0000000000")


# --- adjudications ------------------------------------------------------------

def _adjudication(db, claim_id="CLM-000123", **overrides):
    # Section 10.1 worked example: allowed 120.00 = paid 36.00 + patient 84.00
    row = dict(claim_id=claim_id, allowed_cents=12000, copay_cents=2500, deductible_cents=5000,
               coinsurance_cents=900, paid_cents=3600, patient_resp_cents=8400,
               adjudicated_utc=1_762_300_000_500)
    row.update(overrides)
    cols = ", ".join(row)
    db.execute(f"INSERT INTO adjudications ({cols}) VALUES ({', '.join('?' * len(row))})",
               list(row.values()))


def test_adjudication_accepts_worked_example(db, insert_claim):
    insert_claim(status="ADJUDICATED")
    _adjudication(db)


def test_adjudication_rejects_broken_invariant(db, insert_claim):
    """allowed must equal paid + patient_resp (section 6.3)."""
    insert_claim()
    with pytest.raises(sqlite3.IntegrityError):
        _adjudication(db, paid_cents=3700)


def test_adjudication_rejects_inconsistent_patient_resp(db, insert_claim):
    """patient_resp must equal copay + deductible + coinsurance."""
    insert_claim()
    with pytest.raises(sqlite3.IntegrityError):
        # allowed = paid + patient_resp still holds (3500 + 8500), but the
        # parts 2500 + 5000 + 900 = 8400 do not add up to patient_resp 8500.
        _adjudication(db, paid_cents=3500, patient_resp_cents=8500)


def test_adjudication_requires_existing_claim(db):
    with pytest.raises(sqlite3.IntegrityError):
        _adjudication(db, claim_id="CLM-999999")


def test_adjudication_only_once_per_claim(db, insert_claim):
    """Safety net for 'deductible applied exactly once' (section 10.5)."""
    insert_claim()
    _adjudication(db)
    with pytest.raises(sqlite3.IntegrityError):
        _adjudication(db)


# --- claim_events -------------------------------------------------------------

def _event(db, event_type):
    db.execute("INSERT INTO claim_events (claim_id, correlation_id, service, event_type, event_utc) "
               "VALUES ('CLM-000123', 'c', 'Intake', ?, 1)", (event_type,))


@pytest.mark.parametrize("event_type", EVENT_TYPES)
def test_event_accepts_spec_types(empty_db, event_type):
    _event(empty_db, event_type)


def test_event_rejects_unknown_type(empty_db):
    with pytest.raises(sqlite3.IntegrityError):
        _event(empty_db, "SHIPPED")


def test_event_ids_preserve_insert_order(empty_db):
    for t in ["RECEIVED", "FORWARDED", "VALIDATED"]:
        _event(empty_db, t)
    rows = empty_db.execute("SELECT event_type FROM claim_events ORDER BY id").fetchall()
    assert [r[0] for r in rows] == ["RECEIVED", "FORWARDED", "VALIDATED"]


# --- reference tables ---------------------------------------------------------

def test_patient_plan_must_exist(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO patients VALUES ('P-9', 'X', '19900101', 'PAYER-A', 'NO-PLAN', "
                   "'20260101', '20261231', 0)")


def test_deductible_cannot_go_negative(db):
    """Safety net for the Adjudicator subtracting the deductible twice."""
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE patients SET deductible_remaining_cents = deductible_remaining_cents - 999999 "
                   "WHERE patient_id = 'P-1001'")


@pytest.mark.parametrize("bps", [-1, 10001])
def test_coinsurance_bps_range(db, bps):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO payer_plans VALUES ('X', 'PAYER-A', ?, 0)", (bps,))


@pytest.mark.parametrize("active", [2, -1])
def test_provider_active_is_boolean(db, active):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO providers VALUES ('1111111111', 'X', ?)", (active,))


def test_fee_must_be_positive(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO fee_schedule VALUES ('PAYER-A', '00000', 0)")


# --- File ingestion (section 6.4, step 13) ----------------------------------------------------

def _file(db, stored="s1", **cols):
    row = {"original_name": "a.837", "stored_name": stored, "sha256": "ab", "size_bytes": 10,
           "status": "PROCESSING", "received_utc": 1} | cols
    keys = ", ".join(row)
    db.execute(f"INSERT INTO ingest_files ({keys}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    return db.execute("SELECT last_insert_rowid()").fetchone()[0]


@pytest.mark.parametrize("cols", [
    {"status": "DONE"},
    {"status": "ACCEPTED", "completed_utc": 2},                                       # nothing sent
    {"status": "ACCEPTED", "completed_utc": 2, "claims_total": 2, "claims_sent": 1, "claims_rejected": 1},
    {"status": "PARTIAL", "completed_utc": 2, "claims_total": 1, "claims_sent": 1},   # nothing rejected
    {"status": "REJECTED", "completed_utc": 2, "claims_total": 1, "claims_sent": 1},
    {"status": "REJECTED"},                                                            # final without completed_utc
    {"completed_utc": 2},                                                              # PROCESSING with completed_utc
    {"claims_total": 3, "claims_sent": 1},                                             # total != sent + rejected
    {"size_bytes": -1},
])
def test_ingest_files_rejects_inconsistent_rows(empty_db, cols):
    with pytest.raises(sqlite3.IntegrityError):
        _file(empty_db, **cols)


def test_ingest_files_accepts_every_final_status(empty_db):
    _file(empty_db, "a", status="ACCEPTED", completed_utc=2, claims_total=1, claims_sent=1)
    _file(empty_db, "b", status="PARTIAL", completed_utc=2, claims_total=2, claims_sent=1, claims_rejected=1)
    _file(empty_db, "c", status="REJECTED", completed_utc=2, error_code="F004")
    _file(empty_db, "d", status="REJECTED", completed_utc=2, claims_total=1, claims_rejected=1)
    with pytest.raises(sqlite3.IntegrityError):
        _file(empty_db, "a")  # stored_name is unique


@pytest.mark.parametrize("outcome,corr,code", [
    ("SENT", None, None),            # sent without a correlation ID
    ("SENT", "x", "C001"),           # sent with an error code
    ("REJECTED", None, None),        # rejected without a code
    ("REJECTED", "x", "C001"),       # rejected with a correlation ID
    ("LOST", None, None),
])
def test_ingest_claims_outcome_matches_its_columns(empty_db, outcome, corr, code):
    fid = _file(empty_db)
    with pytest.raises(sqlite3.IntegrityError):
        empty_db.execute("INSERT INTO ingest_claims (file_id, seq, claim_id, correlation_id, outcome, error_code) "
                         "VALUES (?, 1, 'CLM-1', ?, ?, ?)", (fid, corr, outcome, code))


def test_ingest_claims_need_their_file(empty_db):
    with pytest.raises(sqlite3.IntegrityError):
        empty_db.execute("INSERT INTO ingest_claims (file_id, seq, claim_id, correlation_id, outcome) "
                         "VALUES (999, 1, 'CLM-1', 'x', 'SENT')")


def test_duplicate_file_lookup_is_indexed(empty_db):
    plan = empty_db.execute("EXPLAIN QUERY PLAN SELECT 1 FROM ingest_files WHERE sha256 = ? "
                            "AND status IN ('ACCEPTED', 'PARTIAL')", ("ab",)).fetchall()
    assert any("ix_ingest_files_sha" in r["detail"] for r in plan)
