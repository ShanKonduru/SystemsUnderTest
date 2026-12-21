"""C++ <-> Python byte compatibility over MSMQ (DESIGN.md section 14.5, top risk).

The C++ services send with the MSMQ C API (body type VT_UI1|VT_VECTOR); test tools
and the API use the COM API through pywin32. These tests prove both directions
deliver exactly the same bytes, correlation ID and app-specific value.

Every test uses its own temporary queue.
"""
from __future__ import annotations

import struct
import subprocess
import uuid

import pytest

from cpp_tools import hcqtool, hcqtool_json

pytestmark = [pytest.mark.integration, pytest.mark.msmq]

win32com_client = pytest.importorskip("win32com.client")

MQ_RECEIVE_ACCESS = 1
MQ_SEND_ACCESS = 2
MQ_DENY_NONE = 0
MQ_SINGLE_MESSAGE = 3

HEADER = struct.Struct("<IHHI36sq")  # section 4.1, 56 bytes
CLAIM = struct.Struct("<20s16s10s8s8s5s8sHq")  # section 4.2, 85 bytes


def _msmq_running() -> bool:
    r = subprocess.run(["sc", "query", "MSMQ"], capture_output=True, text=True)
    return "RUNNING" in r.stdout


if not _msmq_running():
    pytest.skip("MSMQ service is not running on this machine", allow_module_level=True)


@pytest.fixture
def queue():
    path = f".\\private$\\hctest.py.{uuid.uuid4().hex[:8]}"
    hcqtool("create", path)
    yield path
    hcqtool("delete", path, check=False)


def com_open(path: str, access: int):
    info = win32com_client.Dispatch("MSMQ.MSMQQueueInfo")
    info.PathName = path
    return info.Open(access, MQ_DENY_NONE)


def com_receive(path: str):
    q = com_open(path, MQ_RECEIVE_ACCESS)
    try:
        # Receive(Transaction, WantDestinationQueue, WantBody, ReceiveTimeout), all positional:
        # with pythoncom.Missing or keyword arguments the timeout is ignored (blocks forever),
        # and Transaction must be a real value (None is "parameter is incorrect").
        return q.Receive(MQ_SINGLE_MESSAGE, False, True, 2000)
    finally:
        q.Close()


def fixed(value: str, width: int) -> bytes:
    return value.encode("ascii").ljust(width, b"\0")


def test_struct_sizes_agree_with_cpp():
    assert HEADER.size == 56
    assert CLAIM.size == 85


def test_cpp_send_python_receive_same_bytes(queue):
    sent = hcqtool_json("send-sample", queue, "--type", "1", "--claim", "CLM-000777")

    m = com_receive(queue)

    assert m is not None
    body = bytes(m.Body)
    assert body.hex() == sent["body_hex"]
    assert len(body) == 141
    assert m.Label == "ClaimSubmit"
    assert m.AppSpecific == 1

    magic, version, msg_type, body_length, corr, _created = HEADER.unpack_from(body)
    assert (magic, version, msg_type, body_length) == (0x4C434348, 1, 1, 85)
    assert corr.decode("ascii") == sent["correlation_id"]

    claim = CLAIM.unpack_from(body, 56)
    assert claim[0].rstrip(b"\0") == b"CLM-000777"
    assert claim[2] == b"1234567893"  # exactly full: no terminator
    assert claim[7:] == (1, 15000)


def test_cpp_and_python_use_the_same_body_type(queue):
    """VT_ARRAY|VT_UI1 (0x2011) on both sides; with VT_VECTOR|VT_UI1 COM cannot read .Body."""
    cpp = hcqtool_json("send-sample", queue)
    assert cpp is not None
    from_cpp = hcqtool_json("receive", queue, "--timeout", "2000")

    q = com_open(queue, MQ_SEND_ACCESS)
    try:
        msg = win32com_client.Dispatch("MSMQ.MSMQMessage")
        msg.Body = b"\x01\x02"
        msg.Send(q, MQ_SINGLE_MESSAGE)
    finally:
        q.Close()
    from_python = hcqtool_json("receive", queue, "--timeout", "2000")

    assert from_cpp["body_type"] == from_python["body_type"] == 0x2011


def test_cpp_correlation_id_is_guid_bytes_le(queue):
    sent = hcqtool_json("send-sample", queue)
    m = com_receive(queue)
    raw = bytes(m.CorrelationId)
    assert len(raw) == 20
    assert raw[:16] == uuid.UUID(sent["correlation_id"]).bytes_le
    assert raw[16:] == b"\0\0\0\0"


@pytest.mark.parametrize("msg_type,size", [(1, 141), (2, 141), (3, 159), (4, 124)])
def test_every_message_type_crosses_unchanged(queue, msg_type, size):
    sent = hcqtool_json("send-sample", queue, "--type", str(msg_type))
    m = com_receive(queue)
    assert len(bytes(m.Body)) == size
    assert bytes(m.Body).hex() == sent["body_hex"]
    assert m.AppSpecific == msg_type


def test_python_send_cpp_receive_same_bytes(queue):
    corr = uuid.uuid4()
    header = HEADER.pack(0x4C434348, 1, 1, 85, str(corr).encode("ascii"), 1_794_000_000_000)
    claim = CLAIM.pack(fixed("CLM-000555", 20), fixed("P-1001", 16), b"1234567893", fixed("PAYER-A", 8),
                       b"20261105", b"99213", fixed("J06.9", 8), 2, 30000)
    body = header + claim

    q = com_open(queue, MQ_SEND_ACCESS)
    try:
        msg = win32com_client.Dispatch("MSMQ.MSMQMessage")
        msg.Body = body
        msg.Label = "ClaimSubmit"
        msg.AppSpecific = 1
        msg.CorrelationId = corr.bytes_le + b"\0\0\0\0"
        msg.Send(q, MQ_SINGLE_MESSAGE)
    finally:
        q.Close()

    got = hcqtool_json("receive", queue, "--timeout", "2000")

    assert got["body_hex"] == body.hex()
    assert got["label"] == "ClaimSubmit"
    assert got["app_specific"] == 1
    assert got["correlation_id"] == str(corr)
    decoded = got["decoded"]
    assert decoded["envelope"] == "OK"
    assert (decoded["claim_id"], decoded["units"], decoded["billed_amount_cents"]) == ("CLM-000555", 2, 30000)


def test_python_bytes_with_nul_and_high_values_survive(queue):
    body = bytes(range(256)) * 2
    q = com_open(queue, MQ_SEND_ACCESS)
    try:
        msg = win32com_client.Dispatch("MSMQ.MSMQMessage")
        msg.Body = body
        msg.Send(q, MQ_SINGLE_MESSAGE)
    finally:
        q.Close()
    got = hcqtool_json("receive", queue, "--timeout", "2000")
    assert got["body_hex"] == body.hex()
    assert got["decoded"]["envelope"] != "OK"  # not a Harbor message, but delivered intact


def test_cpp_reports_bad_envelope_for_python_garbage(queue):
    hcqtool("send-hex", queue, "58" * 141)  # wrong magic, right length
    got = hcqtool_json("receive", queue, "--timeout", "2000")
    assert got["decoded"]["envelope"] == "bad magic (expected HCCL)"


def test_receive_on_empty_queue_times_out(queue):
    r = hcqtool("receive", queue, "--timeout", "200", check=False)
    assert r.returncode == 3
    assert r.stdout.strip() == "null"
