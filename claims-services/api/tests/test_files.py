"""Step 13b: the file endpoints (DESIGN.md sections 6.4 and 8), file counts in /api/stats,
the 4th service, and a claim's source file. Real (temp) database and folders, fake MSMQ / SCM."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from conftest import NOW, add_claim
from fastapi.testclient import TestClient

from claimsapi.app import create_app, plain_file_name
from claimsapi.gateways import ServiceState
from claimsapi.settings import FileIngestSettings, Settings
from claimsapi.store import Store

DAY = 86_400_000


@pytest.fixture
def edi(tmp_path: Path) -> FileIngestSettings:
    root = tmp_path / "edi"
    for d in ("inbox", "processing", "archive", "rejected"):
        (root / d).mkdir(parents=True)
    return FileIngestSettings(inbox_dir=root / "inbox", archive_dir=root / "archive", rejected_dir=root / "rejected",
                              max_file_bytes=1000)


@pytest.fixture
def client(db_path: Path, edi: FileIngestSettings, queues, services) -> TestClient:
    settings = Settings(db_path=db_path, file_ingest=edi)
    return TestClient(create_app(settings, store=Store(db_path), queues=queues, services=services,
                                 clock=lambda: NOW))


def add_file(sql: sqlite3.Connection, name: str, *, status: str = "ACCEPTED", sent: int = 1, rejected: int = 0,
             received: int = NOW - 60_000, error_code: str | None = None, detail: str | None = None,
             sha: str | None = None, isa13: str | None = "000000001") -> int:
    stored = f"20261106T211900000_{name}"
    cur = sql.execute(
        "INSERT INTO ingest_files (original_name, stored_name, sha256, size_bytes, interchange_control, status, "
        "error_code, detail, claims_total, claims_sent, claims_rejected, received_utc, completed_utc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (name, stored, sha or hashlib.sha256(name.encode()).hexdigest(), 123, isa13, status, error_code, detail,
         sent + rejected, sent, rejected, received, None if status == "PROCESSING" else received + 50))
    return int(cur.lastrowid or 0)


def add_ingest_claim(sql: sqlite3.Connection, file_id: int, seq: int, claim_id: str, *,
                     correlation_id: str | None = None, error_code: str | None = None) -> None:
    sql.execute("INSERT INTO ingest_claims VALUES (?,?,?,?,?,?,?,?)",
                (file_id, seq, claim_id, correlation_id, "REJECTED" if error_code else "SENT", error_code,
                 "bad" if error_code else None, 10 * seq))


def write_ack(folder: Path, file_row_name: str, ack: dict) -> Path:
    path = folder / f"20261106T211900000_{file_row_name}.ack.json"
    path.write_text(json.dumps(ack), encoding="utf-8")
    return path


# --- /api/services: the 4th service ----------------------------------------------------------------

def test_file_ingest_is_the_first_service(client, sql, services):
    services.states["HarborClaimFileIngest"] = ServiceState(True, "RUNNING", 42)
    sql.execute("INSERT INTO service_heartbeats VALUES ('FileIngest', 42, 'RUNNING', '0.13', ?, ?, 5, 2, ?)",
                (NOW - 60_000, NOW - 1_000, NOW - 3_000))
    first = client.get("/api/services").json()[0]
    assert (first["key"], first["name"], first["scm_name"], first["display_name"]) == \
        ("file_ingest", "FileIngest", "HarborClaimFileIngest", "Harbor Claim File Ingest")
    assert (first["scm_state"], first["pid"], first["heartbeat_age_sec"]) == ("RUNNING", 42, 1.0)
    assert (first["messages_processed"], first["messages_failed"]) == (5, 2), "completed / REJECTED files"


# --- GET /api/files --------------------------------------------------------------------------------------

def test_file_list_newest_first_with_paging(client, sql):
    for i in range(5):
        add_file(sql, f"batch{i}.837", received=NOW - (10 - i) * 1000)
    body = client.get("/api/files", params={"size": 2, "page": 2}).json()
    assert (body["total"], body["page"], body["size"]) == (5, 2, 2)
    assert [f["original_name"] for f in body["items"]] == ["batch2.837", "batch1.837"]
    row = body["items"][0]
    assert set(row) == {"file_id", "original_name", "stored_name", "sha256", "size_bytes", "interchange_control",
                        "status", "error_code", "detail", "claims_total", "claims_sent", "claims_rejected",
                        "received_utc", "completed_utc"}, "the section 5.2 ingest_files columns"


def test_file_list_filters(client, sql):
    add_file(sql, "Good.837")
    add_file(sql, "mixed.x12", status="PARTIAL", sent=1, rejected=1, isa13="000000777")
    add_file(sql, "broken.edi", status="REJECTED", sent=0, rejected=0, error_code="F004", sha="ab" * 32)
    add_file(sql, "busy.837", status="PROCESSING", sent=0)

    def names(**params: str) -> list[str]:
        return sorted(f["original_name"] for f in client.get("/api/files", params=params).json()["items"])

    assert names(status="partial") == ["mixed.x12"]
    assert names(status="REJECTED") == ["broken.edi"]
    assert names(q="good") == ["Good.837"], "names match case-insensitively"
    assert names(q="ABAB") == ["broken.edi"], "part of the SHA-256"
    assert names(q="777") == ["mixed.x12"], "ISA13"
    assert names(q=".837") == ["Good.837", "busy.837"]
    assert names(status="ACCEPTED", q="busy") == []


@pytest.mark.parametrize("query", ["size=0", "size=201", "page=0"])
def test_file_list_paging_limits(client, query):
    assert client.get(f"/api/files?{query}").status_code == 422


# --- GET /api/files/{id} -----------------------------------------------------------------------------------

def test_file_detail_joins_each_claim_to_the_pipeline(client, sql, edi):
    fid = add_file(sql, "mixed.837", status="PARTIAL", sent=3, rejected=1)
    add_ingest_claim(sql, fid, 1, "CLM-000801", correlation_id="c-1")
    add_ingest_claim(sql, fid, 2, "clm-000802", correlation_id="c-2")      # Intake upper-cases it
    add_ingest_claim(sql, fid, 3, "CLM-000803", correlation_id="c-3")      # not stored by Intake yet
    add_ingest_claim(sql, fid, 4, "", error_code="C001")
    add_claim(sql, "CLM-000801", status="ADJUDICATED", correlation_id="c-1", validated=NOW, adjudicated=NOW)
    add_claim(sql, "CLM-000802", status="REJECTED", reject_code="V002", correlation_id="c-2", validated=NOW)
    ack = {"file": "20261106T211900000_mixed.837", "status": "PARTIAL", "claims_sent": 3}
    ack_path = write_ack(edi.archive_dir, "mixed.837", ack)

    body = client.get(f"/api/files/{fid}").json()
    assert body["file"]["status"] == "PARTIAL"
    claims = body["claims"]
    assert [c["seq"] for c in claims] == [1, 2, 3, 4], "file order"
    assert [(c["outcome"], c["pipeline_claim_id"], c["claim_status"], c["reject_code"]) for c in claims] == [
        ("SENT", "CLM-000801", "ADJUDICATED", None),
        ("SENT", "CLM-000802", "REJECTED", "V002"),
        ("SENT", None, None, None),
        ("REJECTED", None, None, None),
    ]
    assert (claims[3]["error_code"], claims[3]["detail"], claims[3]["segment_no"]) == ("C001", "bad", 40)
    assert body["ack"] == ack, "the ack exactly as on disk"
    assert body["ack_path"] == str(ack_path)


def test_a_rejected_file_reads_its_ack_from_the_rejected_folder(client, sql, edi):
    fid = add_file(sql, "broken.837", status="REJECTED", sent=0, error_code="F004", detail="segment 17: ...")
    ack = {"status": "REJECTED", "file_errors": [{"code": "F004", "detail": "segment 17: ..."}]}
    write_ack(edi.archive_dir, "broken.837", {"wrong": "folder"})
    write_ack(edi.rejected_dir, "broken.837", ack)
    body = client.get(f"/api/files/{fid}").json()
    assert (body["file"]["error_code"], body["claims"], body["ack"]) == ("F004", [], ack)


def test_no_ack_while_processing_or_when_it_is_missing_or_broken(client, sql, edi):
    busy = add_file(sql, "busy.837", status="PROCESSING", sent=0)
    write_ack(edi.archive_dir, "busy.837", {"stale": True})  # never read for a PROCESSING file
    missing = add_file(sql, "missing.837")
    broken = add_file(sql, "broken.837")
    (edi.archive_dir / "20261106T211900000_broken.837.ack.json").write_text("{ not json", encoding="utf-8")
    for fid in (busy, missing, broken):
        body = client.get(f"/api/files/{fid}").json()
        assert (body["ack"], body["ack_path"]) == (None, None), fid


def test_unknown_file_is_404_and_a_bad_id_422(client):
    assert client.get("/api/files/999").status_code == 404
    assert client.get("/api/files/abc").status_code == 422


def test_file_endpoints_say_503_on_a_database_from_before_step_13(client, sql):
    sql.execute("DROP TABLE ingest_claims")
    sql.execute("DROP TABLE ingest_files")
    for path in ("/api/files", "/api/files/1"):
        r = client.get(path)
        assert r.status_code == 503, path
        assert "Setup-Db.ps1" in r.json()["detail"]
    s = client.get("/api/stats").json()["files"]
    assert s["all"]["received"] == 0, "stats still answer, with zero files"
    add_claim(sql, "CLM-1")
    assert client.get("/api/claims/CLM-1").json()["file"] is None


# --- /api/claims/{id}: the file a claim came from --------------------------------------------------------------

def test_claim_detail_names_its_source_file(client, sql):
    first = add_file(sql, "monday.837")
    add_ingest_claim(sql, first, 1, "CLM-000810", correlation_id="c-mon")
    second = add_file(sql, "tuesday.837")  # resubmission: another correlation ID, Intake keeps the first
    add_ingest_claim(sql, second, 1, "CLM-000810", correlation_id="c-tue")
    add_claim(sql, "CLM-000810", correlation_id="c-mon")
    add_claim(sql, "CLM-000999", correlation_id="c-api")  # came through POST /api/claims
    assert client.get("/api/claims/CLM-000810").json()["file"] == \
        {"file_id": first, "original_name": "monday.837", "seq": 1}
    assert client.get("/api/claims/CLM-000999").json()["file"] is None


# --- /api/stats: file counts -------------------------------------------------------------------------------------

def test_stats_count_files_today_and_all(client, sql):
    add_file(sql, "a.837")
    add_file(sql, "b.837", status="PARTIAL", sent=1, rejected=1)
    add_file(sql, "c.837", status="REJECTED", sent=0, error_code="F001")
    add_file(sql, "d.837", status="PROCESSING", sent=0)
    add_file(sql, "old.837", received=NOW - 2 * DAY)
    add_file(sql, "old2.837", status="REJECTED", sent=0, rejected=2, received=NOW - 2 * DAY)
    files = client.get("/api/stats").json()["files"]
    assert files["today"] == {"received": 4, "processing": 1, "accepted": 1, "partial": 1, "rejected": 1}
    assert files["all"] == {"received": 6, "processing": 1, "accepted": 2, "partial": 1, "rejected": 2}


def test_stats_with_no_files(client):
    zero = {"received": 0, "processing": 0, "accepted": 0, "partial": 0, "rejected": 0}
    assert client.get("/api/stats").json()["files"] == {"all": zero, "today": zero}


# --- POST /api/files (demo upload) ----------------------------------------------------------------------------------

def test_upload_writes_the_bytes_into_the_inbox(client, edi):
    content = b"ISA*00*...~\r\nIEA*1*000000001~"
    r = client.post("/api/files", params={"name": "batch1.837"}, content=content,
                    headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 202
    body = r.json()
    target = edi.inbox_dir / "batch1.837"
    assert body == {"name": "batch1.837", "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                    "inbox_path": str(target)}
    assert target.read_bytes() == content, "byte for byte, CR/LF kept"
    assert [p.name for p in edi.inbox_dir.iterdir()] == ["batch1.837"], "no temporary file left behind"


def test_upload_accepts_any_pattern_case_insensitively_and_broken_content(client, edi):
    for name in ("A.X12", "b.edi"):
        assert client.post("/api/files", params={"name": name}, content=b"not x12 at all").status_code == 202
    assert client.post("/api/files", params={"name": "empty.837"}, content=b"").status_code == 202, \
        "an empty file is the service's F001 to report"
    assert sorted(p.name for p in edi.inbox_dir.iterdir()) == ["A.X12", "b.edi", "empty.837"]


@pytest.mark.parametrize("name", ["", "../x.837", "..\\x.837", "sub/x.837", "C:x.837", ".hidden.837", "x.837.",
                                  "x .837 ", "a*b.837", "caf\u00e9.837", "tab\t.837", "x" * 197 + ".837"])
def test_upload_refuses_names_that_are_not_plain_file_names(client, edi, name):
    r = client.post("/api/files", params={"name": name}, content=b"x")
    assert r.status_code == 422, name
    assert list(edi.inbox_dir.iterdir()) == []


def test_upload_refuses_names_the_service_would_ignore(client, edi):
    r = client.post("/api/files", params={"name": "claims.txt"}, content=b"x")
    assert r.status_code == 422
    assert "*.837; *.x12; *.edi" in r.json()["detail"]
    assert client.post("/api/files", content=b"x").status_code == 422, "name is required"


def test_upload_size_limit_leaves_room_to_demo_f007(client, edi):
    assert client.post("/api/files", params={"name": "big.837"}, content=b"x" * 1500).status_code == 202, \
        "over max_file_bytes (1000): the service rejects it with F007"
    r = client.post("/api/files", params={"name": "huge.837"}, content=b"x" * 2001)
    assert r.status_code == 413
    assert not (edi.inbox_dir / "huge.837").exists()


def test_upload_does_not_overwrite_a_waiting_file(client, edi):
    (edi.inbox_dir / "same.837").write_bytes(b"first")
    r = client.post("/api/files", params={"name": "same.837"}, content=b"second")
    assert r.status_code == 409
    assert (edi.inbox_dir / "same.837").read_bytes() == b"first"
    assert [p.name for p in edi.inbox_dir.iterdir()] == ["same.837"], "temporary file removed"


def test_upload_without_an_inbox_is_503(client, edi):
    edi.inbox_dir.rmdir()
    r = client.post("/api/files", params={"name": "a.837"}, content=b"x")
    assert r.status_code == 503
    assert "creates it when it starts" in r.json()["detail"]


def test_plain_file_name():
    assert plain_file_name("batch 1 (copy).837")
    assert plain_file_name("x" * 200)
    assert not plain_file_name("x" * 201)


# --- settings: [file_ingest] -----------------------------------------------------------------------------------------

def test_file_ingest_settings_from_config_ini():
    s = Settings.from_ini_text(
        "[file_ingest]\n"
        "inbox_dir = D:\\drop\\in\n"
        "archive_dir = D:\\drop\\done\n"
        "rejected_dir = D:\\drop\\bad\n"
        "file_patterns = *.837 ; *.TXT;\n"
        "max_file_bytes = 2048\n")
    f = s.file_ingest
    assert (f.inbox_dir, f.archive_dir, f.rejected_dir) == (Path(r"D:\drop\in"), Path(r"D:\drop\done"),
                                                            Path(r"D:\drop\bad"))
    assert (f.file_patterns, f.max_file_bytes) == (("*.837", "*.TXT"), 2048)
    assert f.matches("a.txt") and f.matches("B.837") and not f.matches("a.edi")


def test_file_ingest_settings_default_to_section_11():
    f = Settings.from_ini_text("").file_ingest
    assert f.inbox_dir == Path(r"C:\ProgramData\HarborClaims\edi\inbox")
    assert f.file_patterns == ("*.837", "*.x12", "*.edi")
    assert f.max_file_bytes == 10_485_760
