"""Unit-test fixtures: the real schema and seed in a temp database, fake MSMQ and SCM."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from claimsapi.app import create_app
from claimsapi.gateways import PeekedMessage, QueueNotFound, ServiceState
from claimsapi.settings import Settings
from claimsapi.store import Store

AUT_DB = Path(__file__).resolve().parents[2] / "db"
NOW = 1_794_000_000_000  # fixed clock: 2026-11-06T21:20:00Z


@dataclass
class FakeQueues:
    messages: dict[str, list[PeekedMessage]] = field(default_factory=dict)
    missing: set[str] = field(default_factory=set)
    sent: list[tuple[str, bytes, str, bytes, int]] = field(default_factory=list)

    def _check(self, path: str) -> None:
        if path in self.missing:
            raise QueueNotFound(path)

    def depth(self, path: str) -> int:
        self._check(path)
        return len(self.messages.get(path, []))

    def peek(self, path: str, top: int) -> list[PeekedMessage]:
        self._check(path)
        return self.messages.get(path, [])[:top]

    def send(self, path: str, body: bytes, label: str, correlation_id: bytes, app_specific: int) -> None:
        self._check(path)
        self.sent.append((path, body, label, correlation_id, app_specific))


@dataclass
class FakeServices:
    states: dict[str, ServiceState] = field(default_factory=dict)

    def state(self, scm_name: str) -> ServiceState:
        return self.states.get(scm_name, ServiceState(False, "NOT_INSTALLED", None))


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "claims.db"
    conn = sqlite3.connect(path)
    conn.executescript((AUT_DB / "schema.sql").read_text(encoding="utf-8"))
    conn.executescript((AUT_DB / "seed.sql").read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def sql(db_path: Path) -> Iterator[sqlite3.Connection]:
    """A writable connection for test setup (the API itself only reads)."""
    conn = sqlite3.connect(db_path, isolation_level=None)
    yield conn
    conn.close()


@pytest.fixture
def settings(db_path: Path) -> Settings:
    return Settings(db_path=db_path)


@pytest.fixture
def queues() -> FakeQueues:
    return FakeQueues()


@pytest.fixture
def services() -> FakeServices:
    return FakeServices()


@pytest.fixture
def client(settings: Settings, queues: FakeQueues, services: FakeServices) -> TestClient:
    app = create_app(settings, store=Store(settings.db_path), queues=queues, services=services, clock=lambda: NOW)
    return TestClient(app)


def add_claim(sql: sqlite3.Connection, claim_id: str, *, status: str = "RECEIVED", received: int = NOW - 60_000,
              payer: str = "PAYER-A", patient: str = "P-1001", reject_code: str | None = None,
              validated: int | None = None, adjudicated: int | None = None,
              correlation_id: str = "3f2a0000-0000-4000-8000-000000000001") -> None:
    plan = {"PAYER-A": "PA-PPO", "SELF": None}.get(payer)
    sql.execute(
        "INSERT INTO claims (claim_id, correlation_id, patient_id, provider_npi, payer_code, plan_code, "
        "service_date, cpt_code, icd10_code, units, billed_amount_cents, status, reject_code, reject_reason, "
        "received_utc, validated_utc, adjudicated_utc, updated_utc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (claim_id, correlation_id, patient, "1234567893", payer, plan if status != "RECEIVED" else None,
         "20261101", "99213", "J06.9", 1, 15000, status, reject_code, "test" if reject_code else None,
         received, validated, adjudicated, adjudicated or validated or received))
