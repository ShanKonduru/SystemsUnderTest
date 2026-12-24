"""Unit tests for db/seed.sql.

Checks that the reference data matches the worked examples in DESIGN.md
section 10, fits the fixed-width message fields of section 4, and contains the
rows that the validation rules (V003, V004, V005) need for negative tests.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from conftest import SEED_SQL, apply_sql

# Fixed-width field sizes from DESIGN.md section 4.2 / 4.3
FIELD_WIDTH = {"patient_id": 16, "payer_code": 8, "plan_code": 8, "cpt_code": 5}


def npi_check_digit_ok(npi: str) -> bool:
    """CMS NPI check: Luhn over the 80840 prefix plus the 10 digits."""
    if not re.fullmatch(r"\d{10}", npi):
        return False
    digits = [int(c) for c in "80840" + npi]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def is_yyyymmdd(s: str) -> bool:
    try:
        datetime.strptime(s, "%Y%m%d")
        return len(s) == 8
    except ValueError:
        return False


# --- Section 10 worked example ------------------------------------------------

def test_worked_example_patient(db):
    p = db.execute("SELECT * FROM patients WHERE patient_id = 'P-1001'").fetchone()
    assert (p["payer_code"], p["plan_code"]) == ("PAYER-A", "PA-PPO")
    # Section 10 lists 2026-01-01 -> 2027-12-31 (extended from 2026-12-31 so the demo works through 2027).
    assert (p["coverage_start"], p["coverage_end"]) == ("20260101", "20271231")
    assert p["deductible_remaining_cents"] == 5000


def test_worked_example_plan(db):
    plan = db.execute("SELECT * FROM payer_plans WHERE plan_code = 'PA-PPO'").fetchone()
    assert (plan["coinsurance_bps"], plan["copay_cents"]) == (2000, 2500)


def test_worked_example_fee_and_provider(db):
    fee = db.execute("SELECT allowed_amount_cents FROM fee_schedule "
                     "WHERE payer_code = 'PAYER-A' AND cpt_code = '99213'").fetchone()[0]
    assert fee == 12000
    assert db.execute("SELECT active FROM providers WHERE npi = '1234567893'").fetchone()[0] == 1


def test_worked_example_math_from_seed(db):
    """Section 10.1: billed $150, 1 unit -> allowed 120.00, paid 36.00, patient 84.00."""
    fee = db.execute("SELECT allowed_amount_cents FROM fee_schedule "
                     "WHERE payer_code='PAYER-A' AND cpt_code='99213'").fetchone()[0]
    plan = db.execute("SELECT * FROM payer_plans WHERE plan_code='PA-PPO'").fetchone()
    deductible_left = db.execute("SELECT deductible_remaining_cents FROM patients "
                                 "WHERE patient_id='P-1001'").fetchone()[0]

    allowed = min(15000, fee * 1)
    copay = min(plan["copay_cents"], allowed)
    remaining = allowed - copay
    deductible = min(deductible_left, remaining)
    remaining -= deductible
    coinsurance = (remaining * plan["coinsurance_bps"] + 5000) // 10000
    paid = remaining - coinsurance
    patient_resp = copay + deductible + coinsurance

    assert (allowed, paid, patient_resp) == (12000, 3600, 8400)


# --- Fits the message contracts -----------------------------------------------

@pytest.mark.parametrize("table,column", [
    ("patients", "patient_id"), ("patients", "payer_code"), ("patients", "plan_code"),
    ("payer_plans", "plan_code"), ("payer_plans", "payer_code"),
    ("fee_schedule", "payer_code"), ("fee_schedule", "cpt_code"),
])
def test_values_fit_message_field_width(db, table, column):
    too_long = [r[0] for r in db.execute(f"SELECT {column} FROM {table}")
                if len(r[0]) > FIELD_WIDTH[column]]
    assert too_long == []


def test_values_are_ascii_uppercase_codes(db):
    """Intake upper-cases fields, so reference codes must already be upper case."""
    codes = [r[0] for r in db.execute(
        "SELECT payer_code FROM payer_plans UNION SELECT plan_code FROM payer_plans "
        "UNION SELECT patient_id FROM patients")]
    assert all(c.isascii() and c == c.upper() for c in codes)


def test_cpt_codes_are_five_digits(db):
    assert all(re.fullmatch(r"\d{5}", r[0]) for r in db.execute("SELECT cpt_code FROM fee_schedule"))


@pytest.mark.parametrize("npi", ["1234567893", "1245319599", "1679576722", "1003000126"])
def test_provider_npis_have_valid_check_digit(db, npi):
    assert db.execute("SELECT 1 FROM providers WHERE npi = ?", (npi,)).fetchone()
    assert npi_check_digit_ok(npi)


def test_npi_checker_rejects_bad_digit():
    assert not npi_check_digit_ok("1234567890")
    assert not npi_check_digit_ok("12345")


# --- Internal consistency -----------------------------------------------------

def test_patient_payer_matches_plan_payer(db):
    mismatched = db.execute(
        "SELECT p.patient_id FROM patients p JOIN payer_plans pp ON pp.plan_code = p.plan_code "
        "WHERE pp.payer_code <> p.payer_code").fetchall()
    assert mismatched == []


def test_patient_dates_are_valid(db):
    for r in db.execute("SELECT * FROM patients"):
        assert is_yyyymmdd(r["dob"]) and is_yyyymmdd(r["coverage_start"]) and is_yyyymmdd(r["coverage_end"])
        assert r["coverage_start"] <= r["coverage_end"], r["patient_id"]


def test_every_insured_payer_has_fee_schedule(db):
    payers = {r[0] for r in db.execute("SELECT DISTINCT payer_code FROM payer_plans WHERE payer_code <> 'SELF'")}
    covered = {r[0] for r in db.execute("SELECT DISTINCT payer_code FROM fee_schedule")}
    assert payers <= covered


def test_self_pay_plan_makes_patient_owe_everything(db):
    plan = db.execute("SELECT * FROM payer_plans WHERE plan_code = 'SELF'").fetchone()
    assert (plan["coinsurance_bps"], plan["copay_cents"]) == (10000, 0)


# --- Rows that negative rule tests rely on -----------------------------------

def test_v003_has_expired_and_future_coverage(db):
    assert db.execute("SELECT coverage_end FROM patients WHERE patient_id='P-1006'").fetchone()[0] < "20260101"
    assert db.execute("SELECT coverage_start FROM patients WHERE patient_id='P-1007'").fetchone()[0] > "20271231"


def test_seed_dates_are_still_valid_today(db):
    """Time-bomb detector: the rule tests and the demo need these patients covered (or, for
    P-1007, not yet covered) on today's date, a week back and 30 days ahead. When this
    fails, move the dates in seed.sql and DESIGN.md section 10 forward."""
    today = datetime.now(UTC).date()
    window = [(today + timedelta(days=d)).strftime("%Y%m%d") for d in (-7, 0, 30)]
    for pid in ("P-1001", "P-1002", "P-1003", "P-1004", "P-1005", "P-1008"):
        start, end = db.execute("SELECT coverage_start, coverage_end FROM patients WHERE patient_id = ?",
                                (pid,)).fetchone()
        assert all(start <= d <= end for d in window), f"{pid} coverage {start}-{end} no longer covers {window}"
    start = db.execute("SELECT coverage_start FROM patients WHERE patient_id = 'P-1007'").fetchone()[0]
    assert start > window[-1], f"P-1007 coverage starts {start}; it must stay in the future for V003"


def test_v004_has_inactive_provider(db):
    assert db.execute("SELECT COUNT(*) FROM providers WHERE active = 0").fetchone()[0] >= 1


def test_v005_gaps(db):
    assert db.execute("SELECT COUNT(*) FROM fee_schedule WHERE cpt_code = '99999'").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM fee_schedule WHERE payer_code='PAYER-B' AND cpt_code='93000'").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM fee_schedule WHERE payer_code='SELF'").fetchone()[0] == 0


def test_deductible_variety_for_adjudicator_tests(db):
    values = {r[0] for r in db.execute("SELECT deductible_remaining_cents FROM patients")}
    assert 0 in values                 # deductible already met
    assert any(v >= 100000 for v in values)  # deductible larger than any single claim


# --- Re-run safety -----------------------------------------------------------

def test_reseed_does_not_overwrite_service_changes(db):
    db.execute("UPDATE patients SET deductible_remaining_cents = 0 WHERE patient_id = 'P-1001'")
    apply_sql(db, SEED_SQL)
    assert db.execute("SELECT deductible_remaining_cents FROM patients "
                      "WHERE patient_id='P-1001'").fetchone()[0] == 0


def test_reseed_restores_deleted_rows(db):
    db.execute("DELETE FROM fee_schedule WHERE payer_code='PAYER-A' AND cpt_code='99213'")
    apply_sql(db, SEED_SQL)
    assert db.execute("SELECT COUNT(*) FROM fee_schedule WHERE payer_code='PAYER-A' AND cpt_code='99213'").fetchone()[0] == 1
