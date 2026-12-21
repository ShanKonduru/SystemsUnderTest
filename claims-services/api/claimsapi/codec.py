"""Section 4 binary messages: encode ClaimSubmit, decode any message for previews.

Written from DESIGN.md section 4 with the struct module. Little-endian, packed,
fixed-width ASCII text fields padded with NUL (a full field has no terminator).
"""
from __future__ import annotations

import struct
import uuid
from dataclasses import dataclass
from typing import Any

MAGIC = 0x4C434348  # "HCCL"
VERSION = 1

CLAIM_SUBMIT = 1
CLAIM_RECEIVED = 2
CLAIM_VALIDATED = 3
CLAIM_RESULT = 4

TYPE_NAMES = {
    CLAIM_SUBMIT: "ClaimSubmit",
    CLAIM_RECEIVED: "ClaimReceived",
    CLAIM_VALIDATED: "ClaimValidated",
    CLAIM_RESULT: "ClaimResult",
}

HEADER = struct.Struct("<IHHI36sq")  # 56 bytes

# (name, struct code); "Ns" fields are text
CLAIM_FIELDS: list[tuple[str, str]] = [
    ("claim_id", "20s"),
    ("patient_id", "16s"),
    ("provider_npi", "10s"),
    ("payer_code", "8s"),
    ("service_date", "8s"),
    ("cpt_code", "5s"),
    ("icd10_code", "8s"),
    ("units", "H"),
    ("billed_amount_cents", "q"),
]
VALIDATED_FIELDS = [*CLAIM_FIELDS, ("plan_code", "8s"), ("coinsurance_bps", "H"), ("copay_cents", "q")]
RESULT_FIELDS: list[tuple[str, str]] = [
    ("claim_id", "20s"),
    ("status", "12s"),
    ("reject_code", "4s"),
    ("allowed_cents", "q"),
    ("paid_cents", "q"),
    ("patient_resp_cents", "q"),
    ("processed_utc", "q"),
]

BODIES: dict[int, list[tuple[str, str]]] = {
    CLAIM_SUBMIT: CLAIM_FIELDS,
    CLAIM_RECEIVED: CLAIM_FIELDS,
    CLAIM_VALIDATED: VALIDATED_FIELDS,
    CLAIM_RESULT: RESULT_FIELDS,
}
BODY_STRUCTS = {t: struct.Struct("<" + "".join(code for _, code in f)) for t, f in BODIES.items()}

# Text field widths of ClaimSubmit, for request validation.
CLAIM_TEXT_WIDTHS = {name: int(code[:-1]) for name, code in CLAIM_FIELDS if code.endswith("s")}


class DecodeError(ValueError):
    pass


def text_field(value: str, width: int, name: str) -> bytes:
    raw = value.encode("ascii")  # UnicodeEncodeError for non-ASCII
    if b"\0" in raw:
        raise ValueError(f"{name}: NUL is not allowed")
    if len(raw) > width:
        raise ValueError(f"{name}: at most {width} characters")
    return raw.ljust(width, b"\0")


def read_text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("ascii", errors="replace")


def correlation_bytes(correlation_id: str) -> bytes:
    """PROPID_M_CORRELATIONID: the GUID's 16 bytes in Windows order + 4 zero bytes (section 3)."""
    return uuid.UUID(correlation_id).bytes_le + bytes(4)


def correlation_text(raw: bytes) -> str:
    """Inverse of correlation_bytes; '' if the 20 bytes are not in that form."""
    raw = bytes(raw)
    if len(raw) != 20 or raw[16:] != bytes(4) or raw[:16] == bytes(16):
        return ""
    return str(uuid.UUID(bytes_le=raw[:16]))


@dataclass(frozen=True)
class ClaimSubmit:
    claim_id: str
    patient_id: str
    provider_npi: str
    payer_code: str
    service_date: str
    cpt_code: str
    icd10_code: str
    units: int
    billed_amount_cents: int


def encode_claim_submit(claim: ClaimSubmit, correlation_id: str, created_utc: int) -> bytes:
    values: list[Any] = []
    for name, code in CLAIM_FIELDS:
        v = getattr(claim, name)
        values.append(text_field(v, int(code[:-1]), name) if code.endswith("s") else v)
    body = BODY_STRUCTS[CLAIM_SUBMIT].pack(*values)
    header = HEADER.pack(MAGIC, VERSION, CLAIM_SUBMIT, len(body), str(uuid.UUID(correlation_id)).encode("ascii"),
                         created_utc)
    return header + body


@dataclass
class Decoded:
    """What a peeked message contains. `error` explains why header or body is missing."""

    header: dict[str, Any] | None = None
    body: dict[str, Any] | None = None
    type_name: str | None = None
    error: str | None = None


def decode(raw: bytes) -> Decoded:
    """Best effort: never raises. A bad envelope still shows whatever header there is."""
    raw = bytes(raw)
    if len(raw) < HEADER.size:
        return Decoded(error=f"{len(raw)} bytes: shorter than the {HEADER.size}-byte header")
    magic, version, msg_type, body_length, corr, created = HEADER.unpack_from(raw)
    header = {
        "magic": f"0x{magic:08X}",
        "version": version,
        "msg_type": msg_type,
        "body_length": body_length,
        "correlation_id": read_text(corr),
        "created_utc": created,
    }
    out = Decoded(header=header, type_name=TYPE_NAMES.get(msg_type))
    actual = len(raw) - HEADER.size
    if magic != MAGIC:
        out.error = "bad magic"
    elif version != VERSION:
        out.error = f"unsupported version {version}"
    elif msg_type not in BODIES:
        out.error = f"unknown msg_type {msg_type}"
    elif body_length != actual or actual != BODY_STRUCTS[msg_type].size:
        out.error = (f"body_length {body_length}, actual {actual}, "
                     f"{TYPE_NAMES[msg_type]} needs {BODY_STRUCTS[msg_type].size}")
    if out.error:
        return out
    values = BODY_STRUCTS[msg_type].unpack_from(raw, HEADER.size)
    out.body = {
        name: read_text(v) if code.endswith("s") else v
        for (name, code), v in zip(BODIES[msg_type], values, strict=True)
    }
    return out


def hex_dump(raw: bytes, limit: int = 4096) -> str:
    """'49 4d 43 4c ...', at most `limit` bytes (then ' ...')."""
    raw = bytes(raw)
    text = raw[:limit].hex(" ")
    return text + (" ..." if len(raw) > limit else "")
