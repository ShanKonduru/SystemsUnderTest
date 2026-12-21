"""MsmqGateway and ScmGateway against the real local MSMQ and Service Control Manager.
Each test uses its own temporary private queue; the claims.* queues are never touched."""
from __future__ import annotations

import subprocess
import time
import uuid
from collections.abc import Iterator

import pytest

from claimsapi import codec
from claimsapi.gateways import MsmqGateway, QueueNotFound, ScmGateway


def _msmq_running() -> bool:
    return "RUNNING" in subprocess.run(["sc", "query", "MSMQ"], capture_output=True, text=True).stdout


@pytest.fixture
def temp_queue() -> Iterator[str]:
    if not _msmq_running():
        pytest.skip("MSMQ service is not running")
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    path = rf".\private$\hctest.api.{uuid.uuid4().hex[:10]}"
    info = win32com.client.Dispatch("MSMQ.MSMQQueueInfo")
    info.PathName = path
    info.Label = path
    info.Create(True, False)  # transactional, like every claims.* queue
    yield path
    info.Delete()


@pytest.mark.msmq
def test_send_depth_and_peek_round_trip(temp_queue):
    gw = MsmqGateway()
    assert gw.depth(temp_queue) == 0
    assert gw.peek(temp_queue, 5) == []

    corr = str(uuid.uuid4())
    raw = codec.encode_claim_submit(
        codec.ClaimSubmit("CLM-1", "P-1001", "1234567893", "PAYER-A", "20261101", "99213", "J06.9", 1, 15000), corr, 1)
    before = int(time.time() * 1000)
    for _ in range(3):
        gw.send(temp_queue, raw, "ClaimSubmit", codec.correlation_bytes(corr), codec.CLAIM_SUBMIT)

    assert gw.depth(temp_queue) == 3
    peeked = gw.peek(temp_queue, 2)
    assert len(peeked) == 2, "top limits the peek"
    m = peeked[0]
    assert (m.body, m.label, m.app_specific) == (raw, "ClaimSubmit", 1)
    assert codec.correlation_text(m.correlation_id) == corr
    assert m.arrived_utc is not None and before - 2000 <= m.arrived_utc <= int(time.time() * 1000) + 2000
    assert "\\" in m.id
    assert gw.depth(temp_queue) == 3, "peeking removes nothing"


@pytest.mark.msmq
def test_missing_queue(temp_queue):
    gw = MsmqGateway()
    missing = temp_queue + ".missing"
    with pytest.raises(QueueNotFound):
        gw.depth(missing)
    with pytest.raises(QueueNotFound):
        gw.peek(missing, 1)
    with pytest.raises(QueueNotFound):
        gw.send(missing, b"x", "x", bytes(20), 1)


def test_scm_states():
    gw = ScmGateway()
    assert gw.state("HCNoSuchService-" + uuid.uuid4().hex[:6]).state == "NOT_INSTALLED"
    rpc = gw.state("RpcSs")  # always running on Windows
    assert (rpc.installed, rpc.state) == (True, "RUNNING")
    assert rpc.pid is not None
