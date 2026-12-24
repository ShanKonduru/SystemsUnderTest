"""Shared fixtures for the claims services' own (white-box) tests.

These tests check the building blocks: SQL schema, seed data, setup scripts,
the built executables and MSMQ interop (the C++ classes have their own ctest
suite, the monitoring API its own pytest suite in api/).
"""
from __future__ import annotations

import re
import sqlite3
import subprocess
from pathlib import Path

import pytest

AUT_DIR = Path(__file__).resolve().parents[1]
SCHEMA_SQL = AUT_DIR / "db" / "schema.sql"
SEED_SQL = AUT_DIR / "db" / "seed.sql"
CONFIG_INI = AUT_DIR / "config" / "config.ini"
SCRIPTS_DIR = AUT_DIR / "scripts"

QUEUE_NAMES = ["harbor.claims.intake", "harbor.claims.validate", "harbor.claims.adjudicate", "harbor.claims.result",
               "harbor.claims.error"]


# --- Testing modes (pytest -m whitebox / -m operational) ---------------------------------------
# Everything here is white-box (it knows the code, builds and scripts), except the setup and
# service-control scripts and anything that installs or controls Windows services (marker
# admin): those are operational checks.
OPERATIONAL_FILES = {
    "test_check_prereqs.py", "test_service_control_grant.py", "test_service_scripts.py", "test_setup_db.py",
    "test_setup_msmq.py", "test_start_ui.py", "test_virtual_accounts.py",
}


def mode_of_item(item: pytest.Item) -> str:
    if Path(str(item.path)).name in OPERATIONAL_FILES or item.get_closest_marker("admin"):
        return "operational"
    return "whitebox"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--catching", metavar="DEFECT", help="run only the tests marked catches(DEFECT)")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        item.add_marker(getattr(pytest.mark, mode_of_item(item)))
    defect = config.getoption("--catching")
    if defect:
        keep = [i for i in items if any(defect in m.args for m in i.iter_markers("catches"))]
        config.hook.pytest_deselected(items=[i for i in items if i not in keep])
        items[:] = keep


def sc_win32_exit_code(sc_query_output: str) -> int | None:
    """WIN32_EXIT_CODE from `sc query <service>` output, whatever the column padding
    (it differs between Windows builds), or None if the line is missing."""
    m = re.search(r"^\s*WIN32_EXIT_CODE\s*:\s*(\d+)", sc_query_output, re.MULTILINE)
    return int(m.group(1)) if m else None


def apply_sql(con: sqlite3.Connection, *paths: Path) -> None:
    for path in paths:
        con.executescript(path.read_text(encoding="utf-8"))


def open_db(path: str | Path = ":memory:") -> sqlite3.Connection:
    con = sqlite3.connect(path, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


@pytest.fixture
def empty_db():
    """In-memory database with the schema only."""
    con = open_db()
    apply_sql(con, SCHEMA_SQL)
    yield con
    con.close()


@pytest.fixture
def db():
    """In-memory database with the schema and seed data."""
    con = open_db()
    apply_sql(con, SCHEMA_SQL, SEED_SQL)
    yield con
    con.close()


def run_ps(script: str, *args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    """Run one of the scripts PowerShell scripts and capture its output."""
    cmd = [
        "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
        "-File", str(SCRIPTS_DIR / script), *args,
    ]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


@pytest.fixture
def insert_claim(db):
    """Insert a minimal valid claim row; keyword arguments override columns."""

    def _insert(**overrides):
        row = {
            "claim_id": "CLM-000123",
            "correlation_id": "3f2a0000-0000-0000-0000-000000000001",
            "patient_id": "P-1001",
            "provider_npi": "1234567893",
            "payer_code": "PAYER-A",
            "service_date": "20261105",
            "cpt_code": "99213",
            "icd10_code": "J06.9",
            "units": 1,
            "billed_amount_cents": 15000,
            "status": "RECEIVED",
            "received_utc": 1_762_300_000_000,
            "updated_utc": 1_762_300_000_000,
        }
        row.update(overrides)
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        db.execute(f"INSERT INTO claims ({cols}) VALUES ({marks})", list(row.values()))
        return row

    return _insert
