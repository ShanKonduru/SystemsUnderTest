"""Business rules end to end: claims through Intake, Validator and Adjudicator in a private sandbox.

Each test checks one rule of DESIGN.md section 6 at its edge (the last day of coverage, the last
day of timely filing, a rounding half-cent...) on the real executables, and reads the outcome
from the database. Each is also marked with the planted defect (DESIGN.md section 11) that would
break it; tools/defect_matrix.py proves every defect makes its test fail.
"""
from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cpp_tools import exe
from service_env import ServiceEnv, wait_until
from test_ecosystem import drain, ecosystem, status, submit, timeline

pytestmark = [pytest.mark.integration, pytest.mark.msmq]

FINAL = ("ADJUDICATED", "REJECTED")


def day(offset: int) -> str:
    """The UTC date `offset` days from today (V007 uses the UTC calendar day) as YYYYMMDD."""
    return (datetime.now(UTC).date() + timedelta(days=offset)).strftime("%Y%m%d")


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ServiceEnv]:
    e = ServiceEnv(Path(tmp_path_factory.mktemp("rules"))).create()
    edi = e.root / "edi"
    e.write_config("[file_ingest]\n" + "".join(f"{n}_dir = {edi / n}\n" for n in
                                                ("inbox", "processing", "archive", "rejected")))
    try:
        with ecosystem(e):
            yield e
    finally:
        e.cleanup()


def patient(env: ServiceEnv, patient_id: str, *, payer: str = "PAYER-A", plan: str = "PA-HMO",
            start: str = "20200101", end: str = "20301231", deductible: int = 0) -> None:
    env.sql("INSERT INTO patients VALUES (?, 'Test Patient', '19800101', ?, ?, ?, ?, ?)",
            (patient_id, payer, plan, start, end, deductible))


def run(env: ServiceEnv, claim_id: str, **fields: object) -> str:
    submit(env, claim_id, **fields)
    return wait_until(lambda: status(env, claim_id) in FINAL and status(env, claim_id), timeout=30)


def adjudication(env: ServiceEnv, claim_id: str):
    return env.sql("SELECT * FROM adjudications WHERE claim_id = ?", (claim_id,))[0]


def deductible_left(env: ServiceEnv, patient_id: str) -> int:
    return env.sql("SELECT deductible_remaining_cents FROM patients WHERE patient_id = ?",
                   (patient_id,))[0]["deductible_remaining_cents"]


def test_an_unknown_defect_stops_the_service_from_starting(tmp_path):
    e = ServiceEnv(tmp_path).create()
    try:
        r = subprocess.run([str(exe("ClaimValidatorSvc")), "--console", "--config", str(e.config)], capture_output=True,
                           text=True, timeout=20, env=os.environ | {"CLAIMSVC_DEFECTS": "no_such_defect"})
    finally:
        e.cleanup()
    assert r.returncode == 3
    assert "CLAIMSVC_DEFECTS: unknown defect 'no_such_defect'. Known: coverage_end_exclusive" in r.stderr


# --- Validator ---------------------------------------------------------------------------------------

@pytest.mark.catches("coverage_end_exclusive")
def test_a_service_on_the_last_day_of_coverage_is_covered(env):
    patient(env, "P-7001", end=day(-1))
    assert run(env, "CLM-007001", patient_id="P-7001", service_date=day(-1)) == "ADJUDICATED"
    assert run(env, "CLM-007002", patient_id="P-7001", service_date=day(0)) == "REJECTED"


@pytest.mark.catches("timely_filing_off_by_one")
def test_a_claim_exactly_at_the_filing_limit_is_accepted(env):
    patient(env, "P-7002")
    assert run(env, "CLM-007011", patient_id="P-7002", service_date=day(-365)) == "ADJUDICATED"
    assert run(env, "CLM-007012", patient_id="P-7002", service_date=day(-366)) == "REJECTED"
    assert env.sql("SELECT reject_code FROM claims WHERE claim_id = 'CLM-007012'")[0]["reject_code"] == "V007"


@pytest.mark.catches("duplicate_ignores_provider")
def test_the_same_service_from_another_provider_is_not_a_duplicate(env):
    patient(env, "P-7003")
    same = {"patient_id": "P-7003", "cpt_code": "99212", "service_date": day(-3)}
    assert run(env, "CLM-007021", provider_npi="1234567893", **same) == "ADJUDICATED"
    assert run(env, "CLM-007022", provider_npi="1245319599", **same) == "ADJUDICATED"
    assert run(env, "CLM-007023", provider_npi="1234567893", **same) == "REJECTED"
    assert env.sql("SELECT reject_code FROM claims WHERE claim_id = 'CLM-007023'")[0]["reject_code"] == "V008"


# --- Adjudicator -------------------------------------------------------------------------------------

@pytest.mark.catches("units_ignored")
def test_the_allowed_amount_is_the_fee_times_the_units(env):
    patient(env, "P-7004")  # PA-HMO: 10%, $15.00 copay, no deductible left
    assert run(env, "CLM-007031", patient_id="P-7004", cpt_code="99213", units=3,
               billed_amount_cents=50000) == "ADJUDICATED"
    a = adjudication(env, "CLM-007031")
    assert a["allowed_cents"] == 3 * 12000
    assert (a["copay_cents"], a["coinsurance_cents"], a["paid_cents"]) == (1500, 3450, 31050)


@pytest.mark.catches("coinsurance_truncates")
def test_coinsurance_rounds_half_up_to_the_cent(env):
    env.sql("INSERT INTO payer_plans VALUES ('TP-20', 'PAYER-A', 2000, 0)")
    patient(env, "P-7005", plan="TP-20")
    assert run(env, "CLM-007041", patient_id="P-7005", billed_amount_cents=1013) == "ADJUDICATED"
    a = adjudication(env, "CLM-007041")
    assert (a["allowed_cents"], a["coinsurance_cents"], a["paid_cents"]) == (1013, 203, 810)  # 20% = 202.6


@pytest.mark.catches("deductible_not_applied")
def test_the_deductible_used_comes_off_the_patients_remaining_deductible(env):
    patient(env, "P-7006", plan="PA-PPO", deductible=5000)  # 20%, $25.00 copay
    assert run(env, "CLM-007051", patient_id="P-7006", billed_amount_cents=15000) == "ADJUDICATED"
    a = adjudication(env, "CLM-007051")
    assert (a["allowed_cents"], a["copay_cents"], a["deductible_cents"], a["coinsurance_cents"],
            a["paid_cents"]) == (12000, 2500, 5000, 900, 3600)  # DESIGN.md section 10
    assert deductible_left(env, "P-7006") == 0
    assert run(env, "CLM-007052", patient_id="P-7006", billed_amount_cents=15000, service_date=day(-2)) == "ADJUDICATED"
    assert adjudication(env, "CLM-007052")["deductible_cents"] == 0


@pytest.mark.catches("self_payer_uses_deductible")
def test_a_self_pay_claim_leaves_the_deductible_alone(env):
    patient(env, "P-7007", payer="SELF", plan="SELF", deductible=4000)
    assert run(env, "CLM-007061", patient_id="P-7007", payer_code="SELF", billed_amount_cents=3000) == "ADJUDICATED"
    a = adjudication(env, "CLM-007061")
    assert (a["allowed_cents"], a["deductible_cents"], a["coinsurance_cents"], a["paid_cents"],
            a["patient_resp_cents"]) == (3000, 0, 3000, 0, 3000)
    assert deductible_left(env, "P-7007") == 4000


# --- Intake ------------------------------------------------------------------------------------------

@pytest.mark.catches("duplicate_submission_forwarded")
def test_a_resubmitted_finished_claim_is_not_processed_again(env):
    assert run(env, "CLM-007071", patient_id="P-9999") == "REJECTED"  # V002
    wait_until(lambda: any(m["label"].startswith("ClaimResult") for m in drain(env, "result")), timeout=10)
    drain(env, "result")
    submit(env, "CLM-007071", patient_id="P-9999")
    wait_until(lambda: ("Intake", "DUPLICATE_SUBMISSION") in timeline(env, "CLM-007071"), timeout=10)
    forwarded = [e for e in timeline(env, "CLM-007071") if e == ("Intake", "FORWARDED")]
    assert len(forwarded) == 1
    assert drain(env, "result") == []
