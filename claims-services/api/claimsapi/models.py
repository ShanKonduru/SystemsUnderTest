"""Request and response shapes (they also make the OpenAPI document at /docs)."""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .codec import CLAIM_TEXT_WIDTHS


class Health(BaseModel):
    status: str
    version: str
    time_utc: int
    database: str


class ServiceStatus(BaseModel):
    key: str
    name: str
    scm_name: str
    display_name: str
    installed: bool
    scm_state: str
    pid: int | None
    heartbeat_state: str | None
    started_utc: int | None
    last_heartbeat_utc: int | None
    heartbeat_age_sec: float | None
    uptime_sec: float | None
    messages_processed: int
    messages_failed: int
    last_message_utc: int | None
    stale: bool = Field(description="The heartbeat says RUNNING but is older than the stale limit "
                                    "(e.g. the process was killed)")


class QueueStatus(BaseModel):
    key: str
    path: str
    exists: bool
    count: int | None
    oldest_age_sec: float | None


class QueueMessageView(BaseModel):
    id: str
    label: str
    correlation_id: str
    app_specific: int
    size: int
    arrived_utc: int | None
    type_name: str | None
    header: dict[str, Any] | None
    body: dict[str, Any] | None
    decode_error: str | None
    hex: str


class QueueMessages(BaseModel):
    key: str
    path: str
    count: int
    messages: list[QueueMessageView]


class ClaimPage(BaseModel):
    items: list[dict[str, Any]]
    page: int
    size: int
    total: int


class SourceFile(BaseModel):
    file_id: int
    original_name: str
    seq: int


class ClaimDetail(BaseModel):
    claim: dict[str, Any]
    adjudication: dict[str, Any] | None
    events: list[dict[str, Any]]
    file: SourceFile | None = Field(description="The 837 file the claim came in (step 13); null when it was "
                                                "sent straight to harbor.claims.intake")


class ErrorPage(BaseModel):
    items: list[dict[str, Any]]
    page: int
    size: int
    total: int


class FilePage(BaseModel):
    items: list[dict[str, Any]]
    page: int
    size: int
    total: int


class FileDetail(BaseModel):
    file: dict[str, Any]
    claims: list[dict[str, Any]]
    ack: dict[str, Any] | None = Field(description="The <stored name>.ack.json the service wrote, as it is on "
                                                   "disk; null while PROCESSING or when it cannot be read")
    ack_path: str | None


class UploadFileResponse(BaseModel):
    name: str
    size_bytes: int
    sha256: str
    inbox_path: str


_ID_CHARS = re.compile(r"^[\x20-\x7E]*$")  # printable ASCII; the message format is ASCII


class SubmitClaimRequest(BaseModel):
    """POST /api/claims (demo). Only the message format is enforced here: a claim the
    business rules reject is still sent, so the demo can show rejections and errors."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str | None = Field(None, description="Generated (CLM-xxxxxxxxxx) when omitted")
    patient_id: str
    provider_npi: str
    payer_code: str
    service_date: str = Field(description="YYYYMMDD")
    cpt_code: str
    icd10_code: str
    units: int = Field(1, ge=0, le=65535)
    billed_amount_cents: int = Field(ge=-(2**63), le=2**63 - 1)
    correlation_id: str | None = Field(None, description="GUID; generated when omitted")

    @field_validator("claim_id", "patient_id", "provider_npi", "payer_code", "service_date", "cpt_code",
                     "icd10_code")
    @classmethod
    def _fits_the_message(cls, v: str | None, info: Any) -> str | None:
        if v is None:
            return v
        if not _ID_CHARS.match(v):
            raise ValueError("printable ASCII only")
        width = CLAIM_TEXT_WIDTHS[info.field_name]
        if len(v) > width:
            raise ValueError(f"at most {width} characters (section 4.2)")
        return v

    @field_validator("correlation_id")
    @classmethod
    def _guid(cls, v: str | None) -> str | None:
        import uuid

        if v is None:
            return v
        try:
            return str(uuid.UUID(v))
        except ValueError:
            raise ValueError("must be a GUID") from None


class SubmitClaimResponse(BaseModel):
    claim_id: str
    correlation_id: str
