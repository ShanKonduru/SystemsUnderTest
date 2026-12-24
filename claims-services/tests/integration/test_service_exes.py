"""The service executables as processes: command line, config.ini wiring and start-up
failures.

Every test that runs a service uses a private sandbox (service_env.py): its own queues
and database, named in its own config.ini.
"""
from __future__ import annotations

import subprocess
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from cpp_tools import exe, hcqtool, hcqtool_json
from service_env import ConsoleService, ServiceEnv, wait_until

pytestmark = pytest.mark.integration

# exe -> (heartbeat / log name, input queue role, one output queue role)
SERVICES = {
    "ClaimIntakeSvc": ("Intake", "intake", "validate"),
    "ClaimValidatorSvc": ("Validator", "validate", "adjudicate"),
    "ClaimAdjudicatorSvc": ("Adjudicator", "adjudicate", "result"),
}
# Every service exe, including the file drop (it has no input queue; see test_file_ingest_exe.py).
ALL_EXES = [*SERVICES, "ClaimFileIngestSvc"]


@pytest.fixture
def env(tmp_path):
    e = ServiceEnv(tmp_path).create()
    yield e
    e.cleanup()


def run_once(name: str, env: ServiceEnv) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(exe(name)), "--console", "--config", str(env.config)],
                          capture_output=True, text=True, timeout=30)


def recent(days_ago: int = 7) -> str:
    return (datetime.now(UTC).date() - timedelta(days=days_ago)).strftime("%Y%m%d")


def store_claim(env: ServiceEnv, claim_id: str, corr: str, **changes) -> None:
    """The claims row Intake would have written; P-1002 is covered 2025-2027."""
    row = {"patient_id": "P-1002", "provider_npi": "1234567893", "payer_code": "PAYER-A", "service_date": recent(),
           "cpt_code": "99213", "icd10_code": "J06.9", "units": 1, "billed_amount_cents": 15000} | changes
    env.sql("INSERT INTO claims (claim_id, correlation_id, patient_id, provider_npi, payer_code, service_date, "
            "cpt_code, icd10_code, units, billed_amount_cents, status, received_utc, updated_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,'RECEIVED',1,1)",
            (claim_id, corr, row["patient_id"], row["provider_npi"], row["payer_code"], row["service_date"],
             row["cpt_code"], row["icd10_code"], row["units"], row["billed_amount_cents"]))


# --- Shared behavior, every service -------------------------------------------------------------

@pytest.mark.msmq
@pytest.mark.parametrize("name", SERVICES)
def test_missing_input_queue_is_fatal(env, name):
    short, input_role, _ = SERVICES[name]
    hcqtool("delete", env.queues[input_role])
    r = run_once(name, env)
    assert r.returncode == 1
    log = (env.logs / f"{short.lower()}.log").read_text(encoding="utf-8")
    assert f"ERROR [{short}]" in log and "fatal: resolve queue" in log and "queue not found" in log


@pytest.mark.msmq
@pytest.mark.parametrize("name", SERVICES)
def test_missing_output_queue_is_fatal_before_consuming_anything(env, name):
    _, input_role, output_role = SERVICES[name]
    hcqtool("delete", env.queues[output_role])
    hcqtool("send-sample", env.queues[input_role], "--type", "1")
    r = run_once(name, env)
    assert r.returncode == 1
    assert hcqtool_json("peek", env.queues[input_role], "--timeout", "1000"), "the message must stay in the queue"


@pytest.mark.parametrize("name", ALL_EXES)
def test_missing_config_exits_with_code_3(tmp_path, name):
    r = subprocess.run([str(exe(name)), "--console", "--config", str(tmp_path / "nope.ini")],
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 3
    assert "cannot read config file" in r.stderr


@pytest.mark.parametrize("name", ALL_EXES)
@pytest.mark.parametrize("ini,key", [
    ("[common]\nmax_attempts = lots\n", "max_attempts"),
    ("[validator]\ntimely_filing_days = soon\n", "timely_filing_days"),
    ("[file_ingest]\npoll_sec = often\n", "poll_sec"),
])
def test_invalid_config_value_exits_with_code_3(tmp_path, name, ini, key):
    cfg = tmp_path / "config.ini"
    cfg.write_text(ini, encoding="utf-8")
    r = subprocess.run([str(exe(name)), "--console", "--config", str(cfg)], capture_output=True, text=True,
                       timeout=15)
    assert r.returncode == 3
    assert key in r.stderr


@pytest.mark.parametrize("name", ALL_EXES)
@pytest.mark.parametrize("args,code,text", [
    (["--help"], 0, "--console"),
    (["--bogus"], 2, "unknown option"),
    ([], 2, "Not started by the Service Control Manager"),
    (["--console", "--instance", "0"], 2, "--instance must be a number from 1 to 99"),
    (["--console", "--instance"], 2, "--instance needs a number"),
])
def test_command_line(name, args, code, text):
    r = subprocess.run([str(exe(name)), *args], capture_output=True, text=True, timeout=15)
    assert r.returncode == code
    assert text in (r.stdout + r.stderr)


# --- Several instances on one queue (DESIGN.md section 7, "Concurrency") ------------------------

def test_file_ingest_refuses_a_second_instance(tmp_path):
    # Refused before the config is even read.
    r = subprocess.run([str(exe("ClaimFileIngestSvc")), "--console", "--config", str(tmp_path / "config.ini"),
                        "--instance", "2"],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 3
    assert "--instance is not supported" in r.stderr


@pytest.mark.msmq
def test_two_intake_instances_share_the_queue_and_each_has_its_own_heartbeat_and_log(env):
    first = ConsoleService("ClaimIntakeSvc", env)
    second = ConsoleService("ClaimIntakeSvc", env, "--instance", "2")
    try:
        wait_until(lambda: env.heartbeat("Intake") and env.heartbeat("Intake-2"))
        for i in range(20):
            hcqtool("send-sample", env.queues["intake"], "--type", "1", "--claim", f"CLM-INS-{i:02d}",
                    "--correlation", str(uuid.uuid4()))
        wait_until(lambda: len(env.sql("SELECT claim_id FROM claims")) == 20, timeout=30)
        got = [hcqtool_json("receive", env.queues["validate"], "--timeout", "5000") for _ in range(20)]
    finally:
        rc1, rc2 = first.stop(), second.stop()

    assert (rc1, rc2) == (0, 0)
    assert sorted(m["decoded"]["claim_id"] for m in got) == [f"CLM-INS-{i:02d}" for i in range(20)]
    empty = hcqtool("peek", env.queues["validate"], "--timeout", "500", check=False)
    assert (empty.returncode, empty.stdout.strip()) == (3, "null"), "nothing forwarded twice"
    beats = {name: env.heartbeat(name) for name in ("Intake", "Intake-2")}
    assert all(b["state"] == "STOPPED" for b in beats.values())
    assert sum(b["messages_processed"] for b in beats.values()) == 20
    assert beats["Intake"]["pid"] != beats["Intake-2"]["pid"]
    assert "[Intake-2]" in (env.logs / "intake-2.log").read_text(encoding="utf-8")
    assert "[Intake]" in (env.logs / "intake.log").read_text(encoding="utf-8")
    # Events stay attributed to the service, whichever instance did the work.
    assert {r["service"] for r in env.sql("SELECT DISTINCT service FROM claim_events")} == {"Intake"}


# --- ClaimIntakeSvc ---------------------------------------------------------------------------------

@pytest.mark.msmq
def test_intake_reads_and_writes_the_queues_named_in_config(env):
    svc = ConsoleService("ClaimIntakeSvc", env)
    try:
        wait_until(lambda: env.heartbeat("Intake"))
        corr = str(uuid.uuid4())
        hcqtool("send-sample", env.queues["intake"], "--type", "1", "--claim", "CLM-CFG-1", "--correlation", corr)
        got = hcqtool_json("receive", env.queues["validate"], "--timeout", "10000")
        hcqtool("send-hex", env.queues["intake"], "0102", "--correlation", corr)
        err = hcqtool_json("receive", env.queues["error"], "--timeout", "10000")
    finally:
        rc = svc.stop()

    assert rc == 0
    assert got and got["label"] == "ClaimReceived" and got["correlation_id"] == corr
    assert got["decoded"]["claim_id"] == "CLM-CFG-1"
    assert err and err["label"] == "ERR:BAD_ENVELOPE:Intake" and err["body_hex"] == "0102"
    assert env.heartbeat("Intake")["state"] == "STOPPED"


# --- ClaimValidatorSvc --------------------------------------------------------------------------------

def run_validator(env: ServiceEnv, claim_id: str, corr: str, receive_role: str) -> dict | None:
    svc = ConsoleService("ClaimValidatorSvc", env)
    try:
        wait_until(lambda: env.heartbeat("Validator"))
        hcqtool("send-sample", env.queues["validate"], "--type", "2", "--claim", claim_id, "--correlation", corr)
        got = hcqtool_json("receive", env.queues[receive_role], "--timeout", "10000")
    finally:
        assert svc.stop() == 0, svc.output()
    return got


@pytest.mark.msmq
def test_validator_sends_valid_claims_to_the_adjudicate_queue_in_config(env):
    corr = str(uuid.uuid4())
    store_claim(env, "CLM-000701", corr)
    got = run_validator(env, "CLM-000701", corr, "adjudicate")
    assert got and got["label"] == "ClaimValidated" and got["correlation_id"] == corr
    assert env.sql("SELECT status FROM claims")[0]["status"] == "VALIDATED"
    assert env.heartbeat("Validator")["state"] == "STOPPED"


@pytest.mark.msmq
def test_validator_sends_rejections_to_the_result_queue_in_config(env):
    corr = str(uuid.uuid4())
    store_claim(env, "CLM-000702", corr, cpt_code="99999")
    got = run_validator(env, "CLM-000702", corr, "result")
    assert got and got["label"] == "ClaimResult:REJECTED"
    assert got["decoded"]["status"] == "REJECTED"


@pytest.mark.msmq
def test_validator_sends_unknown_claims_to_the_error_queue_in_config(env):
    corr = str(uuid.uuid4())
    got = run_validator(env, "CLM-000703", corr, "error")
    assert got and got["label"] == "ERR:UNKNOWN_CLAIM:Validator"


@pytest.mark.msmq
def test_validator_uses_max_billed_cents_from_config(env):
    env.write_config("[validator]\nmax_billed_cents = 100\n")
    corr = str(uuid.uuid4())
    store_claim(env, "CLM-000704", corr)  # billed 15000 cents
    run_validator(env, "CLM-000704", corr, "result")
    row = env.sql("SELECT reject_code, reject_reason FROM claims")[0]
    assert row["reject_code"] == "V006"
    assert "between 1 and 100 cents" in row["reject_reason"]


@pytest.mark.msmq
def test_validator_uses_timely_filing_days_from_config(env):
    env.write_config("[validator]\ntimely_filing_days = 3\n")
    corr = str(uuid.uuid4())
    store_claim(env, "CLM-000705", corr, service_date=recent(7))
    run_validator(env, "CLM-000705", corr, "result")
    row = env.sql("SELECT reject_code, reject_reason FROM claims")[0]
    assert row["reject_code"] == "V007"
    assert "the filing limit is 3" in row["reject_reason"]


@pytest.mark.msmq
def test_validator_logs_its_rule_settings_at_start(env):
    env.write_config("[validator]\ntimely_filing_days = 90\nmax_billed_cents = 5000\n")
    svc = ConsoleService("ClaimValidatorSvc", env)
    try:
        wait_until(lambda: env.heartbeat("Validator"))
    finally:
        svc.stop()
    log = (env.logs / "validator.log").read_text(encoding="utf-8")
    assert "timely_filing_days 90" in log and "max_billed_cents 5000" in log


# --- ClaimAdjudicatorSvc ------------------------------------------------------------------------

def run_adjudicator(env: ServiceEnv, claim_id: str, corr: str, receive_role: str) -> dict | None:
    svc = ConsoleService("ClaimAdjudicatorSvc", env)
    try:
        wait_until(lambda: env.heartbeat("Adjudicator"))
        hcqtool("send-sample", env.queues["adjudicate"], "--type", "3", "--claim", claim_id, "--correlation", corr)
        got = hcqtool_json("receive", env.queues[receive_role], "--timeout", "10000")
    finally:
        assert svc.stop() == 0, svc.output()
    return got


@pytest.mark.msmq
def test_adjudicator_publishes_to_the_result_queue_in_config(env):
    corr = str(uuid.uuid4())
    store_claim(env, "CLM-000801", corr, patient_id="P-1001")
    env.sql("UPDATE claims SET status = 'VALIDATED', plan_code = 'PA-PPO'")
    got = run_adjudicator(env, "CLM-000801", corr, "result")
    assert got and got["label"] == "ClaimResult:ADJUDICATED" and got["correlation_id"] == corr
    assert got["decoded"]["status"] == "ADJUDICATED"
    row = env.sql("SELECT allowed_cents, paid_cents, patient_resp_cents FROM adjudications")[0]
    assert row["allowed_cents"] == row["paid_cents"] + row["patient_resp_cents"]
    assert got["decoded"]["paid_cents"] == row["paid_cents"]
    left = env.sql("SELECT deductible_remaining_cents AS d FROM patients WHERE patient_id = 'P-1001'")[0]["d"]
    assert left < 5000, "the deductible was used"
    assert env.heartbeat("Adjudicator")["state"] == "STOPPED"


@pytest.mark.msmq
def test_adjudicator_sends_unknown_claims_to_the_error_queue_in_config(env):
    corr = str(uuid.uuid4())
    got = run_adjudicator(env, "CLM-000802", corr, "error")
    assert got and got["label"] == "ERR:UNKNOWN_CLAIM:Adjudicator"
