"""Integration tests for scripts/Setup-Msmq.ps1 against the real local MSMQ.

These tests never delete messages that were already in the queues: the purge
test is skipped unless every queue starts empty.
"""
from __future__ import annotations

import uuid

import pytest

from conftest import QUEUE_NAMES, run_ps

pytestmark = [pytest.mark.integration, pytest.mark.msmq]

win32com_client = pytest.importorskip("win32com.client")

MQ_RECEIVE_ACCESS = 1
MQ_SEND_ACCESS = 2
MQ_PEEK_ACCESS = 32
MQ_DENY_NONE = 0
MQ_SINGLE_MESSAGE = 3


def _msmq_running() -> bool:
    import subprocess
    r = subprocess.run(["sc", "query", "MSMQ"], capture_output=True, text=True)
    return "RUNNING" in r.stdout


if not _msmq_running():
    pytest.skip("MSMQ service is not running on this machine", allow_module_level=True)


def queue_info(name: str):
    info = win32com_client.Dispatch("MSMQ.MSMQQueueInfo")
    info.PathName = f".\\private$\\{name}"
    info.Refresh()
    return info


def is_empty(name: str) -> bool:
    q = queue_info(name).Open(MQ_PEEK_ACCESS, MQ_DENY_NONE)
    try:
        # Pass the arguments positionally as None/None/0. With pythoncom.Missing or
        # keyword arguments the timeout is ignored and Peek blocks forever.
        return q.Peek(None, None, 0) is None
    finally:
        q.Close()


@pytest.fixture(scope="module", autouse=True)
def queues_set_up():
    result = run_ps("Setup-Msmq.ps1")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name", QUEUE_NAMES)
def test_queue_exists_and_is_transactional(name):
    assert queue_info(name).IsTransactional


def test_rerun_is_safe_and_reports_existing_queues():
    result = run_ps("Setup-Msmq.ps1")
    assert result.returncode == 0, result.stdout + result.stderr
    for name in QUEUE_NAMES:
        assert f"Exists    .\\private$\\{name}" in result.stdout
    assert "Created" not in result.stdout


@pytest.mark.parametrize("name", QUEUE_NAMES)
def test_current_user_can_open_queue_for_send_peek_and_receive(name):
    info = queue_info(name)
    for access in (MQ_SEND_ACCESS, MQ_PEEK_ACCESS, MQ_RECEIVE_ACCESS):
        info.Open(access, MQ_DENY_NONE).Close()


def test_purge_empties_queues():
    if not all(is_empty(n) for n in QUEUE_NAMES):
        pytest.skip("Queues already hold messages; not purging real data")

    label = f"setup-msmq-test-{uuid.uuid4()}"
    q = queue_info("harbor.claims.result").Open(MQ_SEND_ACCESS, MQ_DENY_NONE)
    try:
        msg = win32com_client.Dispatch("MSMQ.MSMQMessage")
        msg.Label = label
        msg.Body = "purge me"
        msg.Send(q, MQ_SINGLE_MESSAGE)
    finally:
        q.Close()
    assert not is_empty("harbor.claims.result")

    result = run_ps("Setup-Msmq.ps1", "-Purge")

    assert result.returncode == 0, result.stdout + result.stderr
    assert all(is_empty(n) for n in QUEUE_NAMES)
