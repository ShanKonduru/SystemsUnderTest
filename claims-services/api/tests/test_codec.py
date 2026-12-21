"""Section 4 encoding and decoding, checked byte by byte against the spec offsets."""
from __future__ import annotations

import struct

import pytest

from claimsapi import codec

CORR = "3f2a0000-0000-4000-8000-000000000001"
SAMPLE = codec.ClaimSubmit("CLM-000123", "P-1001", "1234567893", "PAYER-A", "20261105", "99213", "J06.9", 1, 15000)


def test_claim_submit_header_matches_section_4_1():
    raw = codec.encode_claim_submit(SAMPLE, CORR, 1000)
    assert len(raw) == 56 + 85 == 141
    assert raw[:12] == b"HCCL" + bytes([1, 0, 1, 0, 85, 0, 0, 0])
    assert raw[12:48] == CORR.encode()
    assert raw[48:56] == (1000).to_bytes(8, "little")


def test_claim_submit_body_matches_section_4_2():
    body = codec.encode_claim_submit(SAMPLE, CORR, 1000)[56:]
    assert body[0:20] == b"CLM-000123" + bytes(10)
    assert body[20:36] == b"P-1001" + bytes(10)
    assert body[36:46] == b"1234567893", "exactly full: no terminator"
    assert body[46:54] == b"PAYER-A" + bytes(1)
    assert body[54:62] == b"20261105"
    assert body[62:67] == b"99213"
    assert body[67:75] == b"J06.9" + bytes(3)
    assert body[75:77] == bytes([1, 0])
    assert body[77:85] == (15000).to_bytes(8, "little", signed=True)


def test_body_sizes_match_the_spec():
    assert codec.HEADER.size == 56
    assert {t: s.size for t, s in codec.BODY_STRUCTS.items()} == {1: 85, 2: 85, 3: 103, 4: 68}


@pytest.mark.parametrize(("field", "value", "message"), [
    ("claim_id", "C" * 21, "at most 20"),
    ("cpt_code", "992134", "at most 5"),
    ("patient_id", "P-1001\0", "NUL"),
])
def test_encoding_refuses_values_that_do_not_fit(field, value, message):
    claim = codec.ClaimSubmit(**{**SAMPLE.__dict__, field: value})
    with pytest.raises(ValueError, match=message):
        codec.encode_claim_submit(claim, CORR, 1)


def test_decode_round_trip():
    d = codec.decode(codec.encode_claim_submit(SAMPLE, CORR, 1000))
    assert d.error is None
    assert d.type_name == "ClaimSubmit"
    assert d.header == {"magic": "0x4C434348", "version": 1, "msg_type": 1, "body_length": 85,
                        "correlation_id": CORR, "created_utc": 1000}
    assert d.body == {"claim_id": "CLM-000123", "patient_id": "P-1001", "provider_npi": "1234567893",
                      "payer_code": "PAYER-A", "service_date": "20261105", "cpt_code": "99213",
                      "icd10_code": "J06.9", "units": 1, "billed_amount_cents": 15000}


def _message(msg_type: int, body: bytes, body_length: int | None = None) -> bytes:
    length = len(body) if body_length is None else body_length
    return codec.HEADER.pack(codec.MAGIC, 1, msg_type, length, CORR.encode(), 5) + body


def test_decode_claim_result_section_4_4():
    body = struct.pack("<20s12s4sqqqq", b"CLM-1", b"ADJUDICATED", b"", 12000, 3600, 8400, 77)
    d = codec.decode(_message(4, body))
    assert d.type_name == "ClaimResult"
    assert d.body == {"claim_id": "CLM-1", "status": "ADJUDICATED", "reject_code": "", "allowed_cents": 12000,
                      "paid_cents": 3600, "patient_resp_cents": 8400, "processed_utc": 77}


def test_decode_claim_validated_section_4_3():
    claim_part = codec.encode_claim_submit(SAMPLE, CORR, 1)[56:]
    body = claim_part + b"PA-PPO\x00\x00" + struct.pack("<Hq", 2000, 2500)
    d = codec.decode(_message(3, body))
    assert d.body is not None
    assert (d.body["plan_code"], d.body["coinsurance_bps"], d.body["copay_cents"]) == ("PA-PPO", 2000, 2500)


@pytest.mark.parametrize(("raw", "error"), [
    (b"", "shorter than the 56-byte header"),
    (b"XXXX" + bytes(137), "bad magic"),
    (_message(9, bytes(10)), "unknown msg_type 9"),
    (_message(1, bytes(84)), "body_length 84, actual 84, ClaimSubmit needs 85"),
    (_message(1, bytes(85), body_length=99), "body_length 99, actual 85"),
])
def test_decode_never_raises_and_says_what_is_wrong(raw, error):
    d = codec.decode(raw)
    assert d.body is None
    assert d.error is not None and error in d.error


def test_bad_body_still_shows_the_header():
    d = codec.decode(_message(1, bytes(10)))
    assert d.header is not None and d.header["correlation_id"] == CORR


def test_correlation_id_bytes_section_3():
    raw = codec.correlation_bytes(CORR)
    assert len(raw) == 20 and raw[16:] == bytes(4)
    assert raw[:4] == bytes([0x00, 0x00, 0x2A, 0x3F]), "GUID's first field little-endian (Windows order)"
    assert codec.correlation_text(raw) == CORR
    assert codec.correlation_text(bytes(20)) == ""
    assert codec.correlation_text(b"short") == ""


def test_hex_dump_is_bounded():
    assert codec.hex_dump(b"IM") == "49 4d"
    assert codec.hex_dump(bytes(10), limit=2) == "00 00 ..."
