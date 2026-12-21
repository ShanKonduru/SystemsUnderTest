"""ClaimFileIngestSvc.exe as a process (DESIGN.md section 6.4): folders and the output queue come
from config.ini, the heartbeat, a missing queue, and the crash_after_queue_commit hook with a real
process exit. Each test uses a private sandbox (service_env.py): its own queues, database and folders.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from cpp_tools import exe, hcqtool, hcqtool_json
from service_env import ConsoleService, ServiceEnv, wait_until

pytestmark = [pytest.mark.integration, pytest.mark.msmq]

# The section 6.4.1 example file.
EXAMPLE_837 = (
    "ISA*00*          *00*          *ZZ*SUBMITTER01    *ZZ*HARBOR         *261105*1200*^*00501*000000001*0*T*:~\n"
    "GS*HC*SUBMITTER01*HARBOR*20261105*1200*1*X*005010X222A1~\n"
    "ST*837*0001*005010X222A1~\n"
    "BHT*0019*00*BATCH0001*20261105*1200*CH~\n"
    "HL*1**20*1~\n"
    "NM1*85*2*DEMO CLINIC*****XX*1234567893~\n"
    "HL*2*1*22*0~\n"
    "SBR*P*18*******CI~\n"
    "NM1*IL*1*DOE*JOHN****MI*P-1001~\n"
    "NM1*PR*2*BLUE CROSS*****PI*PAYER-A~\n"
    "CLM*CLM-000123*150***11:B:1*Y*A*Y*Y~\n"
    "HI*ABK:J069~\n"
    "LX*1~\n"
    "SV1*HC:99213*150*UN*1***1~\n"
    "DTP*472*D8*20261105~\n"
    "SE*14*0001~\n"
    "GE*1*1~\n"
    "IEA*1*000000001~\n"
)

FOLDERS = ("inbox", "processing", "archive", "rejected")


@pytest.fixture
def env(tmp_path):
    e = ServiceEnv(tmp_path).create()
    e.write_config(file_ingest_ini(tmp_path))
    yield e
    e.cleanup()


def file_ingest_ini(root: Path, extra: str = "") -> str:
    lines = "".join(f"{name}_dir = {root / 'edi' / name}\n" for name in FOLDERS)
    return "[file_ingest]\n" + lines + "poll_sec = 1\n" + extra


def edi(env: ServiceEnv, folder: str) -> Path:
    return env.root / "edi" / folder


def drop(env: ServiceEnv, name: str, text: str) -> None:
    """Write under a temporary name, then rename: how a well-behaved submitter drops a file."""
    tmp = edi(env, "inbox") / (name + ".part")
    tmp.write_bytes(text.encode("ascii"))
    tmp.rename(edi(env, "inbox") / name)


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_creates_its_folders_and_heartbeat_then_stops_cleanly(env):
    svc = ConsoleService("ClaimFileIngestSvc", env)
    try:
        wait_until(lambda: env.heartbeat("FileIngest"))
        for f in FOLDERS:
            assert edi(env, f).is_dir(), f
    finally:
        assert svc.stop() == 0, svc.output()
    assert env.heartbeat("FileIngest")["state"] == "STOPPED"
    log = (env.logs / "fileingest.log").read_text(encoding="utf-8")
    assert str(edi(env, "inbox")) in log, "the start line names the inbox from config.ini"


def test_dropped_file_reaches_the_intake_queue_in_config(env):
    svc = ConsoleService("ClaimFileIngestSvc", env)
    try:
        wait_until(lambda: env.heartbeat("FileIngest"))
        drop(env, "batch1.837", EXAMPLE_837)
        got = hcqtool_json("receive", env.queues["intake"], "--timeout", "15000")
        wait_until(lambda: len(names(edi(env, "archive"))) == 2, timeout=15)
        wait_until(lambda: env.heartbeat("FileIngest")["messages_processed"] == 1, timeout=15)
    finally:
        assert svc.stop() == 0, svc.output()

    assert got and got["label"] == "ClaimSubmit"
    assert got["decoded"]["claim_id"] == "CLM-000123"
    assert got["decoded"]["cpt_code"] == "99213"
    assert got["decoded"]["billed_amount_cents"] == 15000
    stored, ack = names(edi(env, "archive"))
    assert stored.endswith("_batch1.837") and ack == stored + ".ack.json"
    body = json.loads((edi(env, "archive") / ack).read_text(encoding="utf-8"))
    assert body["status"] == "ACCEPTED"
    assert body["sent"][0]["correlation_id"] == got["correlation_id"]
    row = env.sql("SELECT status, claims_sent FROM ingest_files")[0]
    assert (row["status"], row["claims_sent"]) == ("ACCEPTED", 1)
    assert names(edi(env, "inbox")) == [] and names(edi(env, "processing")) == []


def test_rejected_file_goes_to_the_rejected_folder_and_sends_nothing(env):
    svc = ConsoleService("ClaimFileIngestSvc", env)
    try:
        wait_until(lambda: env.heartbeat("FileIngest"))
        drop(env, "broken.837", EXAMPLE_837.replace("SE*14*", "SE*15*"))
        wait_until(lambda: len(names(edi(env, "rejected"))) == 2, timeout=15)
        wait_until(lambda: env.heartbeat("FileIngest")["messages_failed"] == 1, timeout=15)
    finally:
        assert svc.stop() == 0, svc.output()
    empty = hcqtool("peek", env.queues["intake"], "--timeout", "500", check=False)
    assert (empty.returncode, empty.stdout.strip()) == (3, "null"), "nothing was sent"
    ack = next(p for p in edi(env, "rejected").iterdir() if p.name.endswith(".ack.json"))
    assert json.loads(ack.read_text(encoding="utf-8"))["file_errors"][0]["code"] == "F004"


def test_missing_intake_queue_is_fatal(env):
    hcqtool("delete", env.queues["intake"])
    r = subprocess.run([str(exe("ClaimFileIngestSvc")), "--console", "--config", str(env.config)],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 1
    log = (env.logs / "fileingest.log").read_text(encoding="utf-8")
    assert "fatal" in log and "queue not found" in log


def test_crash_after_queue_commit_then_restart_sends_the_same_claim_again(env):
    """Section 6.4.3 crash point 2 with a real process: the claim is on the queue, the database
    never heard of it, the file is still in processing\\. The restart sends it again with the same
    correlation ID (Intake's idempotency check makes that harmless) and files it."""
    env.write_config(file_ingest_ini(env.root) +
                     "[test_hooks]\nenabled = true\ncrash_after_queue_commit = true\n")
    svc = ConsoleService("ClaimFileIngestSvc", env)
    wait_until(lambda: env.heartbeat("FileIngest"))
    drop(env, "crash.837", EXAMPLE_837)
    try:
        code = svc.proc.wait(timeout=20)
    finally:
        out = svc.output()
        svc.out.close()
    assert code == 99, out
    assert len(names(edi(env, "processing"))) == 1
    assert env.sql("SELECT status FROM ingest_files")[0]["status"] == "PROCESSING"
    first = hcqtool_json("receive", env.queues["intake"], "--timeout", "5000")
    assert first, "the claims were committed to MSMQ before the crash"

    env.write_config(file_ingest_ini(env.root))
    svc = ConsoleService("ClaimFileIngestSvc", env)
    try:
        second = hcqtool_json("receive", env.queues["intake"], "--timeout", "15000")
        wait_until(lambda: len(names(edi(env, "archive"))) == 2, timeout=15)
    finally:
        assert svc.stop() == 0, svc.output()
    assert second and second["correlation_id"] == first["correlation_id"]
    assert env.sql("SELECT status FROM ingest_files")[0]["status"] == "ACCEPTED"
    assert env.sql("SELECT COUNT(*) AS n FROM ingest_files")[0]["n"] == 1


def test_a_file_still_being_written_is_not_read_early(env):
    svc = ConsoleService("ClaimFileIngestSvc", env)
    try:
        wait_until(lambda: env.heartbeat("FileIngest"))
        path = edi(env, "inbox") / "slow.837"
        with path.open("wb") as f:  # held open, written in two parts with a pause of several polls
            f.write(EXAMPLE_837[:300].encode("ascii"))
            f.flush()
            time.sleep(3.5)
            assert names(edi(env, "inbox")) == ["slow.837"], "not taken while open"
            f.write(EXAMPLE_837[300:].encode("ascii"))
        wait_until(lambda: len(names(edi(env, "archive"))) == 2, timeout=15)
    finally:
        assert svc.stop() == 0, svc.output()
    assert env.sql("SELECT status FROM ingest_files")[0]["status"] == "ACCEPTED"
