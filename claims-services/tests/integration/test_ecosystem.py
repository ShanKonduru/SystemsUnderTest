"""White-box ecosystem tests: all four service executables together in a private sandbox.

ClaimFileIngestSvc, ClaimIntakeSvc, ClaimValidatorSvc and ClaimAdjudicatorSvc run as --console
processes on their own temporary queues, database and folders (service_env.py), so these
tests can look inside: every decision's claim_events row and the service that wrote it,
error_log, message_attempts, heartbeat counters and the log line each decision writes. The
[test_hooks] fault injection (DESIGN.md section 11: fail_sends, fail_commits,
delay_before_commit_ms) drives the retry, poison and idempotency paths in real processes.

Black-box test platforms check the same flows from the outside on the installed system;
these tests check how the services get there.
"""
from __future__ import annotations

import subprocess
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from cpp_tools import exe, hcqtool, hcqtool_json
from service_env import ConsoleService, ServiceEnv, wait_until

codec = pytest.importorskip("claimsapi.codec", reason="the API package (api) provides the message encoder")

pytestmark = [pytest.mark.integration, pytest.mark.msmq]

# Start order: last stage first (Start-All.ps1); stopped front door first.
EXES = ("ClaimAdjudicatorSvc", "ClaimValidatorSvc", "ClaimIntakeSvc", "ClaimFileIngestSvc")
SHORT = {"ClaimFileIngestSvc": "FileIngest", "ClaimIntakeSvc": "Intake", "ClaimValidatorSvc": "Validator",
         "ClaimAdjudicatorSvc": "Adjudicator"}
FOLDERS = ("inbox", "processing", "archive", "rejected")
RECENT = "20261105"  # inside every seeded coverage window and the 365-day filing limit

FILE_837 = (
    "ISA*00*          *00*          *ZZ*SUBMITTER01    *ZZ*HARBOR         *261105*1200*^*00501*000000001*0*T*:~\n"
    "GS*HC*SUBMITTER01*HARBOR*20261105*1200*1*X*005010X222A1~\n"
    "ST*837*0001*005010X222A1~\n"
    "BHT*0019*00*BATCH0001*20261105*1200*CH~\n"
    "HL*1**20*1~\n"
    "NM1*85*2*DEMO CLINIC*****XX*1234567893~\n"
    "HL*2*1*22*0~\n"
    "SBR*P*18*******CI~\n"
    "NM1*IL*1*DOE*JOHN****MI*P-1002~\n"
    "NM1*PR*2*BLUE CROSS*****PI*PAYER-A~\n"
    "CLM*CLM-000901*150***11:B:1*Y*A*Y*Y~\n"
    "HI*ABK:J069~\n"
    "LX*1~\n"
    "SV1*HC:99214*150*UN*1***1~\n"
    "DTP*472*D8*20261104~\n"
    "SE*14*0001~\n"
    "GE*1*1~\n"
    "IEA*1*000000001~\n"
)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ServiceEnv]:
    e = ServiceEnv(tmp_path).create()
    lines = "".join(f"{name}_dir = {tmp_path / 'edi' / name}\n" for name in FOLDERS)
    e.write_config("[file_ingest]\n" + lines + "poll_sec = 1\n")
    yield e
    e.cleanup()


@contextmanager
def ecosystem(env: ServiceEnv, hooks: dict[str, str] | None = None,
              extra: list[tuple[str, tuple[str, ...]]] | None = None) -> Iterator[dict[str, ConsoleService]]:
    """All four services (plus any extra (exe, args) processes), each with its own [test_hooks]
    from `hooks` if given. Stopped front door first on exit; every exit code must be 0."""
    hooks = hooks or {}
    procs: dict[str, ConsoleService] = {}
    try:
        for name in EXES:
            config = env.hooked_config(name, hooks[name]) if name in hooks else None
            procs[name] = ConsoleService(name, env, config=config)
        for i, (name, args) in enumerate(extra or []):
            config = env.hooked_config(f"{name}.{i}", hooks[name]) if name in hooks else None
            procs[f"{name}#{i}"] = ConsoleService(name, env, *args, config=config)
        wait_until(lambda: all(env.heartbeat(s) and env.heartbeat(s)["state"] == "RUNNING" for s in SHORT.values()),
                   timeout=20)
        yield procs
    finally:
        codes = {key: procs[key].stop() for key in reversed(list(procs))}
    assert all(code == 0 for code in codes.values()), {k: (c, procs[k].output()) for k, c in codes.items() if c}


def submit(env: ServiceEnv, claim_id: str, *, correlation: str | None = None, **fields: object) -> str:
    corr = correlation or str(uuid.uuid4())
    values = {"claim_id": claim_id, "patient_id": "P-1001", "provider_npi": "1234567893", "payer_code": "PAYER-A",
              "service_date": RECENT, "cpt_code": "99213", "icd10_code": "J06.9", "units": 1,
              "billed_amount_cents": 15000} | fields
    raw = codec.encode_claim_submit(codec.ClaimSubmit(**values), corr, 0)  # type: ignore[arg-type]
    hcqtool("send-hex", env.queues["intake"], raw.hex(), "--label", "ClaimSubmit", "--app", "1",
            "--correlation", corr)
    return corr


def drain(env: ServiceEnv, role: str) -> list[dict]:
    out = []
    while True:
        r = hcqtool("receive", env.queues[role], "--timeout", "300", check=False)
        if r.returncode != 0:
            return out
        out.append(__import__("json").loads(r.stdout))


def empty(env: ServiceEnv, role: str) -> bool:
    r = hcqtool("peek", env.queues[role], "--timeout", "200", check=False)
    return r.returncode == 3


def timeline(env: ServiceEnv, claim_id: str) -> list[tuple[str, str]]:
    return [(r["service"], r["event_type"]) for r in
            env.sql("SELECT service, event_type FROM claim_events WHERE claim_id = ? ORDER BY id", (claim_id,))]


def status(env: ServiceEnv, claim_id: str) -> str | None:
    rows = env.sql("SELECT status FROM claims WHERE claim_id = ?", (claim_id,))
    return rows[0]["status"] if rows else None


def log(env: ServiceEnv, short: str) -> str:
    return (env.logs / f"{short.lower()}.log").read_text(encoding="utf-8")


def counters(env: ServiceEnv) -> dict[str, tuple[int, int]]:
    return {s: (env.heartbeat(s)["messages_processed"], env.heartbeat(s)["messages_failed"]) for s in SHORT.values()}


def drop(env: ServiceEnv, name: str, text: str) -> None:
    inbox = env.root / "edi" / "inbox"
    wait_until(lambda: inbox.is_dir(), timeout=10)
    tmp = inbox / (name + ".part")
    tmp.write_bytes(text.encode("ascii"))
    tmp.rename(inbox / name)


# --- Every decision branch, across all four services -------------------------------------------------

@pytest.mark.timeout(120)
def test_every_decision_branch_through_all_four_services(env):
    with ecosystem(env):
        paid = submit(env, "CLM-000801")
        submit(env, "CLM-000802", cpt_code="99999")              # V005: not in the fee schedule
        submit(env, "CLM-000803", patient_id="P-9999")           # V002: unknown patient
        bad = str(uuid.uuid4())
        hcqtool("send-hex", env.queues["intake"], "deadbeef", "--label", "ClaimSubmit", "--app", "1",
                "--correlation", bad)                            # BAD_ENVELOPE
        drop(env, "batch.837", FILE_837)                         # through File Ingest
        wait_until(lambda: status(env, "CLM-000801") == "ADJUDICATED" and status(env, "CLM-000901") == "ADJUDICATED"
                   and status(env, "CLM-000802") == "REJECTED" and status(env, "CLM-000803") == "REJECTED",
                   timeout=60)
        submit(env, "CLM-000801", correlation=paid)              # duplicate after the claim finished
        wait_until(lambda: ("Intake", "DUPLICATE_SUBMISSION") in timeline(env, "CLM-000801"), timeout=20)
        wait_until(lambda: all(empty(env, r) for r in ("intake", "validate", "adjudicate")), timeout=20)

    # Who decided what, in which order (section 6).
    assert timeline(env, "CLM-000801") == [
        ("Intake", "RECEIVED"), ("Intake", "FORWARDED"), ("Validator", "VALIDATED"),
        ("Adjudicator", "ADJUDICATED"), ("Adjudicator", "RESULT_PUBLISHED"), ("Intake", "DUPLICATE_SUBMISSION")]
    assert timeline(env, "CLM-000802") == [
        ("Intake", "RECEIVED"), ("Intake", "FORWARDED"), ("Validator", "REJECTED"), ("Validator", "RESULT_PUBLISHED")]
    reasons = {r["claim_id"]: r["reject_code"] for r in env.sql("SELECT claim_id, reject_code FROM claims")}
    assert (reasons["CLM-000802"], reasons["CLM-000803"]) == ("V005", "V002")
    adj = env.sql("SELECT * FROM adjudications WHERE claim_id = 'CLM-000801'")[0]
    assert (adj["allowed_cents"], adj["deductible_cents"], adj["paid_cents"]) == (12000, 5000, 3600)
    file_claim = env.sql("SELECT i.outcome AS status, c.status AS claim_status FROM ingest_claims i "
                         "JOIN claims c ON c.correlation_id = i.correlation_id")
    assert [(r["status"], r["claim_status"]) for r in file_claim] == [("SENT", "ADJUDICATED")]

    # Routing: 4 results (2 paid, 2 rejected), 1 error copy, nothing left anywhere else.
    results = drain(env, "result")
    assert sorted(m["label"] for m in results) == ["ClaimResult:ADJUDICATED"] * 2 + ["ClaimResult:REJECTED"] * 2
    errors = drain(env, "error")
    assert [(m["label"], m["body_hex"]) for m in errors] == [("ERR:BAD_ENVELOPE:Intake", "deadbeef")]
    assert [(r["service"], r["error_code"]) for r in env.sql("SELECT * FROM error_log")] == [("Intake", "BAD_ENVELOPE")]
    assert env.sql("SELECT COUNT(*) AS n FROM message_attempts")[0]["n"] == 0

    # Heartbeat counters: Intake took 6 messages (4 + the file's claim + the duplicate), the
    # Validator 4, the Adjudicator 2, File Ingest 1 file; nothing failed.
    assert counters(env) == {"FileIngest": (1, 0), "Intake": (6, 0), "Validator": (4, 0), "Adjudicator": (2, 0)}
    assert all(env.heartbeat(s)["state"] == "STOPPED" for s in SHORT.values())

    # Each decision is in its service's own log.
    assert "CLM-000801 received and forwarded" in log(env, "Intake")
    assert "CLM-000801 duplicate submission ignored" in log(env, "Intake")
    assert "BAD_ENVELOPE" in log(env, "Intake")
    assert "CLM-000801 VALIDATED (plan PA-PPO" in log(env, "Validator")
    assert "CLM-000802 REJECTED V005" in log(env, "Validator")
    assert "CLM-000803 REJECTED V002" in log(env, "Validator")
    assert "CLM-000801 ADJUDICATED: " in log(env, "Adjudicator")
    assert "batch.837 ACCEPTED" in log(env, "FileIngest") or "ACCEPTED" in log(env, "FileIngest")


# --- Retry, poison and idempotency through the fault-injection hooks ------------------------------------

@pytest.mark.timeout(120)
def test_a_refused_send_is_retried_and_the_claim_still_goes_through(env):
    with ecosystem(env, hooks={"ClaimValidatorSvc": "fail_sends = 1\n"}):
        submit(env, "CLM-000811")
        wait_until(lambda: status(env, "CLM-000811") == "ADJUDICATED", timeout=60)

    assert timeline(env, "CLM-000811") == [
        ("Intake", "RECEIVED"), ("Intake", "FORWARDED"), ("Validator", "RETRY"), ("Validator", "VALIDATED"),
        ("Adjudicator", "ADJUDICATED"), ("Adjudicator", "RESULT_PUBLISHED")]
    retry = env.sql("SELECT detail FROM claim_events WHERE event_type = 'RETRY'")[0]["detail"]
    assert retry.startswith("attempt 1 of 3 failed: TEST HOOK fail_sends")
    assert counters(env)["Validator"] == (1, 1)
    assert env.sql("SELECT COUNT(*) AS n FROM message_attempts")[0]["n"] == 0, "cleared after the success"
    v = log(env, "Validator")
    assert "TEST HOOKS fault injection is ON" in v and "send #1 to adjudicate refused" in v and "RETRY message" in v
    assert len(drain(env, "result")) == 1


@pytest.mark.timeout(120)
def test_a_failed_commit_after_payment_republishes_without_paying_twice(env):
    """The Adjudicator's SQLite commit (adjudication + deductible) succeeds, its MSMQ commit
    fails: the redelivery must find the stored adjudication and re-publish it (section 6.3)."""
    with ecosystem(env, hooks={"ClaimAdjudicatorSvc": "fail_commits = 1\n"}):
        corr = submit(env, "CLM-000821")
        wait_until(lambda: not empty(env, "result"), timeout=60)
        wait_until(lambda: env.sql("SELECT COUNT(*) AS n FROM message_attempts")[0]["n"] == 0, timeout=20)

    results = drain(env, "result")
    assert [m["correlation_id"] for m in results] == [corr], "one result: the failed commit's send never appeared"
    assert env.sql("SELECT COUNT(*) AS n FROM adjudications")[0]["n"] == 1
    assert env.sql("SELECT deductible_remaining_cents AS d FROM patients WHERE patient_id = 'P-1001'")[0]["d"] == 0
    assert env.sql("SELECT deductible_cents AS d FROM adjudications")[0]["d"] == 5000, "the deductible used once"
    assert [e for _, e in timeline(env, "CLM-000821")].count("ADJUDICATED") == 1
    assert ("Adjudicator", "RETRY") in timeline(env, "CLM-000821")
    a = log(env, "Adjudicator")
    assert "commit #1" in a and "already adjudicated; stored result re-published" in a
    assert counters(env)["Adjudicator"] == (1, 1)


@pytest.mark.timeout(120)
def test_three_refused_sends_make_a_poison_message(env):
    with ecosystem(env, hooks={"ClaimValidatorSvc": "fail_sends = 1-3\n"}):
        corr = submit(env, "CLM-000831")
        wait_until(lambda: status(env, "CLM-000831") == "ERROR", timeout=60)
        wait_until(lambda: not empty(env, "error"), timeout=20)

    errors = drain(env, "error")
    assert [(m["label"], m["correlation_id"]) for m in errors] == [("ERR:MAX_RETRIES:Validator", corr)]
    row = env.sql("SELECT * FROM error_log")[0]
    assert (row["service"], row["error_code"]) == ("Validator", "MAX_RETRIES")
    assert row["detail"].startswith("failed 3 times; last error: TEST HOOK fail_sends")
    events = [e for s, e in timeline(env, "CLM-000831") if s == "Validator"]
    assert events == ["RETRY", "RETRY", "RETRY", "ERROR"]
    assert drain(env, "result") == [] and empty(env, "adjudicate")
    assert counters(env)["Validator"] == (1, 3)
    assert env.sql("SELECT COUNT(*) AS n FROM message_attempts")[0]["n"] == 0


@pytest.mark.timeout(120)
def test_a_failed_poison_commit_sends_one_error_copy_and_logs_once(env):
    """Section 7: the handler sees a message at most 3 times, even when the poison delivery's
    MSMQ commit fails; the redelivery only re-sends the harbor.claims.error copy."""
    hooks = {"ClaimValidatorSvc": "fail_sends = 1-3\nfail_commits = 1\n"}
    with ecosystem(env, hooks=hooks):
        submit(env, "CLM-000841")
        wait_until(lambda: not empty(env, "error"), timeout=60)
        wait_until(lambda: env.sql("SELECT COUNT(*) AS n FROM message_attempts")[0]["n"] == 0, timeout=20)

    assert len(drain(env, "error")) == 1
    assert env.sql("SELECT COUNT(*) AS n FROM error_log")[0]["n"] == 1
    events = [e for s, e in timeline(env, "CLM-000841") if s == "Validator"]
    assert events.count("ERROR") == 1
    assert events.count("RETRY") == 4, "three handler failures and the failed poison commit"
    assert "sent to the error queue again" in log(env, "Validator")


@pytest.mark.timeout(180)
def test_two_validators_racing_with_a_widened_window_validate_each_claim_once(env):
    """Competing consumers (section 7, --instance) with delay_before_commit_ms holding every
    transaction open: copies of the same claims race through Intake and two Validators."""
    hooks = {"ClaimValidatorSvc": "delay_before_commit_ms = 200\n"}
    with ecosystem(env, hooks=hooks, extra=[("ClaimValidatorSvc", ("--instance", "2"))]):
        wait_until(lambda: env.heartbeat("Validator-2") and env.heartbeat("Validator-2")["state"] == "RUNNING",
                   timeout=20)
        ids = [f"CLM-00085{i}" for i in range(5)]
        for _ in range(3):
            for i, cid in enumerate(ids):
                submit(env, cid, service_date=f"202611{i + 1:02d}")
        wait_until(lambda: all(status(env, c) == "ADJUDICATED" for c in ids), timeout=120)
        wait_until(lambda: all(empty(env, r) for r in ("intake", "validate", "adjudicate")), timeout=60)

    for cid in ids:
        events = [e for _, e in timeline(env, cid)]
        assert (events.count("VALIDATED"), events.count("ADJUDICATED")) == (1, 1), (cid, events)
    assert env.sql("SELECT COUNT(*) AS n FROM adjudications")[0]["n"] == 5
    both = (env.heartbeat("Validator")["messages_processed"], env.heartbeat("Validator-2")["messages_processed"])
    assert sum(both) >= 5, both


# --- Configuration and logging failures at start-up ------------------------------------------------------

def test_a_service_that_cannot_open_its_log_stops_at_start_and_consumes_nothing(env, tmp_path):
    not_a_folder = tmp_path / "logs-is-a-file"
    not_a_folder.write_text("x", encoding="utf-8")
    config = env.root / "config.badlog.ini"
    config.write_text(env.config.read_text(encoding="utf-8").replace(f"log_dir = {env.logs}",
                                                                      f"log_dir = {not_a_folder}"), encoding="utf-8")
    submit(env, "CLM-000861")
    r = subprocess.run([str(exe("ClaimIntakeSvc")), "--console", "--config", str(config)],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 1
    assert "cannot open log file" in (r.stdout + r.stderr)
    got = hcqtool_json("peek", env.queues["intake"], "--timeout", "1000")
    assert got and got["decoded"]["claim_id"] == "CLM-000861", "the claim is still waiting"
    assert env.sql("SELECT COUNT(*) AS n FROM claims")[0]["n"] == 0


@pytest.mark.parametrize("hook,value", [("fail_sends", "3-1"), ("fail_commits", "x"), ("delay_before_commit_ms", "-1")])
def test_a_bad_fault_hook_value_is_a_configuration_error(env, hook, value):
    config = env.hooked_config(f"bad-{hook}", f"{hook} = {value}\n")
    r = subprocess.run([str(exe("ClaimValidatorSvc")), "--console", "--config", str(config)],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 3
    assert hook in r.stderr
