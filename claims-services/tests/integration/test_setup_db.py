"""Integration tests for scripts/Setup-Db.ps1.

Each test runs the real script against its own temporary data folder, so the
real C:\\ProgramData\\HarborClaims database is never touched.
"""
from __future__ import annotations

import re
import sqlite3
import subprocess

import pytest

from conftest import CONFIG_INI, open_db, run_ps

pytestmark = pytest.mark.integration


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "HarborClaims"


def setup_db(data_dir, *extra):
    result = run_ps("Setup-Db.ps1", "-DataDir", str(data_dir), *extra)
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def test_first_run_creates_folders_config_and_db(data_dir):
    out = setup_db(data_dir).stdout
    assert (data_dir / "logs").is_dir()
    assert (data_dir / "config.ini").read_bytes() == CONFIG_INI.read_bytes()
    assert (data_dir / "claims.db").is_file()
    assert "Database ready" in out


def test_database_is_in_wal_mode(data_dir):
    setup_db(data_dir)
    con = sqlite3.connect(data_dir / "claims.db")
    try:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        con.close()


def test_database_has_seed_data_and_no_claims(data_dir):
    setup_db(data_dir)
    con = open_db(data_dir / "claims.db")
    try:
        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("patients", "providers", "payer_plans", "fee_schedule", "claims")}
        assert counts == {"patients": 8, "providers": 4, "payer_plans": 6, "fee_schedule": 23, "claims": 0}
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        con.close()


def test_baseline_is_a_clean_seeded_copy(data_dir):
    setup_db(data_dir)
    con = open_db(data_dir / "claims.db")
    con.execute("UPDATE patients SET deductible_remaining_cents = 0 WHERE patient_id = 'P-1001'")
    con.close()

    setup_db(data_dir)  # re-run: live data kept, baseline rebuilt from seed

    base = sqlite3.connect(data_dir / "claims.baseline.db")
    try:
        assert base.execute("PRAGMA journal_mode").fetchone()[0] == "delete"  # one self-contained file
        assert base.execute("SELECT deductible_remaining_cents FROM patients "
                            "WHERE patient_id='P-1001'").fetchone()[0] == 5000
        assert base.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 0
    finally:
        base.close()
    assert not (data_dir / "claims.baseline.db.tmp").exists()


def test_rerun_keeps_edited_config(data_dir):
    setup_db(data_dir)
    cfg = data_dir / "config.ini"
    cfg.write_text("; edited by operator\n", encoding="utf-8")
    out = setup_db(data_dir).stdout
    assert cfg.read_text(encoding="utf-8") == "; edited by operator\n"
    assert "Kept existing" in out


def test_rerun_keeps_existing_data(data_dir):
    setup_db(data_dir)
    con = open_db(data_dir / "claims.db")
    con.execute("UPDATE patients SET deductible_remaining_cents = 0 WHERE patient_id = 'P-1001'")
    con.execute("INSERT INTO claims (claim_id, correlation_id, patient_id, provider_npi, payer_code, "
                "service_date, cpt_code, icd10_code, units, billed_amount_cents, status, received_utc, "
                "updated_utc) VALUES ('CLM-000001', 'c', 'P-1001', '1234567893', 'PAYER-A', '20261105', "
                "'99213', 'J06.9', 1, 15000, 'RECEIVED', 1, 1)")
    con.close()

    setup_db(data_dir)

    con = open_db(data_dir / "claims.db")
    try:
        assert con.execute("SELECT deductible_remaining_cents FROM patients "
                           "WHERE patient_id='P-1001'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 1
    finally:
        con.close()


def test_reset_restores_a_clean_database(data_dir):
    setup_db(data_dir)
    con = open_db(data_dir / "claims.db")
    con.execute("UPDATE patients SET deductible_remaining_cents = 0 WHERE patient_id = 'P-1001'")
    con.close()

    out = setup_db(data_dir, "-Reset").stdout

    assert "Deleted" in out
    con = open_db(data_dir / "claims.db")
    try:
        assert con.execute("SELECT deductible_remaining_cents FROM patients "
                           "WHERE patient_id='P-1001'").fetchone()[0] == 5000
    finally:
        con.close()


def test_reset_fails_clearly_when_database_is_locked(data_dir):
    """A service holding the database open must not lead to a half-deleted database."""
    setup_db(data_dir)
    holder = open_db(data_dir / "claims.db")
    holder.execute("BEGIN EXCLUSIVE")
    try:
        result = run_ps("Setup-Db.ps1", "-DataDir", str(data_dir), "-Reset")
        assert result.returncode != 0
        assert "Stop the Harbor services" in (result.stdout + result.stderr)
    finally:
        holder.execute("ROLLBACK")
        holder.close()


# --- Permissions: the services (LocalSystem) and the user share the WAL files ----------------

def parse_icacls(output: str, path) -> list[dict]:
    """`icacls <path>` output -> [{who, flags}], e.g. {"who": "dom\\user", "flags": {"OI", "CI", "M"}}.
    Inherited rules carry the "I" flag."""
    rules = []
    for line in output.splitlines():
        line = line.strip()
        if line.lower().startswith(str(path).lower()):
            line = line[len(str(path)):].strip()
        m = re.match(r"^(.+?):((?:\([A-Z,]+\))+)$", line)
        if m:
            rules.append({"who": m.group(1).lower(), "flags": set(re.findall(r"[A-Z]+", m.group(2)))})
    return rules


def _acl(path) -> list[dict]:
    """Access rules on `path`, read with icacls. (Not Get-Acl: on GitHub's Windows runners
    Windows PowerShell cannot load the module that provides it.)"""
    r = subprocess.run(["icacls", str(path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    rules = parse_icacls(r.stdout, path)
    assert rules, r.stdout
    return rules


def _me() -> str:
    r = subprocess.run(["whoami"], capture_output=True, text=True, timeout=30)
    return r.stdout.strip().lower()


def _can_modify(rule: dict) -> bool:
    return bool(rule["flags"] & {"M", "F"})


def _inherited(rule: dict) -> bool:
    return "I" in rule["flags"]


def test_parse_icacls():
    out = ("C:\\data\\HarborClaims NT AUTHORITY\\SYSTEM:(I)(OI)(CI)(F)\n"
           "                       HOST\\me:(OI)(CI)(M)\n"
           "                       BUILTIN\\Users:(I)(OI)(CI)(RX)\n"
           "\nSuccessfully processed 1 files; Failed processing 0 files\n")
    rules = parse_icacls(out, "C:\\data\\HarborClaims")
    assert rules == [
        {"who": "nt authority\\system", "flags": {"I", "OI", "CI", "F"}},
        {"who": "host\\me", "flags": {"OI", "CI", "M"}},
        {"who": "builtin\\users", "flags": {"I", "OI", "CI", "RX"}},
    ]


def test_data_folder_grants_the_user_inheritable_modify(data_dir):
    out = setup_db(data_dir).stdout
    assert "modify access" in out
    mine = [r for r in _acl(data_dir) if r["who"] == _me() and not _inherited(r) and _can_modify(r)]
    assert mine, "explicit Modify grant for the current user"
    assert {"OI", "CI"} <= mine[0]["flags"], "inherited by files and folders created later"


def test_files_created_later_inherit_the_grant(data_dir):
    """Stands in for claims.db-wal / -shm created by a service: inheritance does not
    depend on who creates the file."""
    setup_db(data_dir)
    later = data_dir / "claims.db-shm.example"
    later.write_bytes(b"x")
    assert any(r["who"] == _me() and _inherited(r) and _can_modify(r) for r in _acl(later))


def test_grant_to_another_account(data_dir):
    setup_db(data_dir, "-GrantTo", "NT AUTHORITY\\Authenticated Users")
    rules = _acl(data_dir)
    assert any(r["who"] == "nt authority\\authenticated users" and not _inherited(r) and _can_modify(r)
               for r in rules)


def test_rerun_keeps_a_single_grant(data_dir):
    setup_db(data_dir)
    setup_db(data_dir)
    mine = [r for r in _acl(data_dir) if r["who"] == _me() and not _inherited(r)]
    assert len(mine) == 1, mine


def test_rerun_without_rights_on_a_service_file_warns_and_still_applies_the_schema(data_dir):
    """A file in the data folder whose permissions this account cannot change (as with files the
    services create as LocalSystem): icacls reports "Access is denied" on stderr. The script must
    warn and carry on (Windows PowerShell 5.1 used to turn that stderr line into a terminating
    error under ErrorActionPreference = 'Stop', so the schema was never applied)."""
    setup_db(data_dir)
    locked = data_dir / "service-owned.bin"
    locked.write_bytes(b"x")
    # OWNER RIGHTS (S-1-3-4) read-only takes away the owner's implicit right to change the ACL.
    r = subprocess.run(["icacls", str(locked), "/inheritance:r", "/grant:r", "*S-1-3-4:(R)", "*S-1-1-0:(R)"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    probe = subprocess.run(["icacls", str(locked), "/grant", "*S-1-1-0:(M)"], capture_output=True, text=True,
                           timeout=60)
    assert probe.returncode != 0, "the test file must refuse ACL changes, or this test proves nothing"
    try:
        result = setup_db(data_dir)
        out = result.stdout + result.stderr
        assert "Could not grant" in out, out
        assert "Database ready" in out, out
    finally:
        locked.unlink(missing_ok=True)  # deleting needs rights on the folder, not on the file
