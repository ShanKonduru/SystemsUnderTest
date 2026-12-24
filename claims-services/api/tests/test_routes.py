"""Every section 8 endpoint against a real (temp) database and fake MSMQ / SCM."""
from __future__ import annotations

import re
import uuid

import pytest
from conftest import NOW, add_claim

from claimsapi import codec
from claimsapi.gateways import PeekedMessage, ServiceState

Q = r".\private$\harbor.claims."


# --- health ------------------------------------------------------------------------------------

def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["database"] == "ok"
    assert r.json()["time_utc"] == NOW


def test_health_answers_without_a_database(client, db_path):
    db_path.unlink()
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["database"].startswith("error: database not found")


def test_data_endpoints_say_503_without_a_database(client, db_path):
    db_path.unlink()
    r = client.get("/api/claims")
    assert r.status_code == 503
    assert "database not found" in r.json()["detail"]


# --- services --------------------------------------------------------------------------------------

def _heartbeat(sql, name, *, state="RUNNING", pid=10, started=NOW - 600_000, last=NOW - 2_000, processed=7, failed=1,
               last_message=NOW - 5_000):
    sql.execute("INSERT INTO service_heartbeats VALUES (?,?,?,?,?,?,?,?,?)",
                (name, pid, state, "0.8", started, last, processed, failed, last_message))


def test_services_combines_scm_and_heartbeat(client, sql, services):
    services.states["HarborClaimIntake"] = ServiceState(True, "RUNNING", 10)
    _heartbeat(sql, "Intake")
    by_key = {s["key"]: s for s in client.get("/api/services").json()}
    assert list(by_key) == ["file_ingest", "intake", "validator", "adjudicator"], "pipeline order"
    intake = by_key["intake"]
    assert (intake["name"], intake["scm_name"], intake["display_name"]) == \
        ("Intake", "HarborClaimIntake", "Harbor Claim Intake")
    assert (intake["installed"], intake["scm_state"], intake["pid"]) == (True, "RUNNING", 10)
    assert (intake["heartbeat_state"], intake["heartbeat_age_sec"], intake["uptime_sec"]) == ("RUNNING", 2.0, 600.0)
    assert (intake["messages_processed"], intake["messages_failed"]) == (7, 1)
    assert intake["last_message_utc"] == NOW - 5_000
    assert intake["stale"] is False


def test_service_without_heartbeat_or_install(client):
    v = {s["key"]: s for s in client.get("/api/services").json()}["validator"]
    assert (v["installed"], v["scm_state"], v["pid"]) == (False, "NOT_INSTALLED", None)
    assert (v["heartbeat_state"], v["heartbeat_age_sec"], v["uptime_sec"], v["stale"]) == (None, None, None, False)
    assert (v["messages_processed"], v["messages_failed"]) == (0, 0)


def test_a_silent_running_heartbeat_is_stale(client, sql):
    _heartbeat(sql, "Validator", last=NOW - 16_000)  # killed: no STOPPED row was written
    _heartbeat(sql, "Adjudicator", state="STOPPED", last=NOW - 3_600_000)
    by_key = {s["key"]: s for s in client.get("/api/services").json()}
    assert by_key["validator"]["stale"] is True
    assert by_key["adjudicator"]["stale"] is False, "a cleanly stopped service is not stale"
    assert by_key["adjudicator"]["uptime_sec"] is None


# --- queues ----------------------------------------------------------------------------------------------

def _peeked(raw: bytes, *, arrived: int | None = NOW - 30_000, corr: str = "3f2a0000-0000-4000-8000-000000000001",
            label: str = "ClaimSubmit") -> PeekedMessage:
    return PeekedMessage(id="{guid}\\1", label=label, body=raw, correlation_id=codec.correlation_bytes(corr),
                         app_specific=1, arrived_utc=arrived)


SUBMIT = codec.encode_claim_submit(
    codec.ClaimSubmit("CLM-1", "P-1001", "1234567893", "PAYER-A", "20261101", "99213", "J06.9", 1, 15000),
    "3f2a0000-0000-4000-8000-000000000001", 5)


def test_queues_report_depth_and_oldest_age(client, queues):
    queues.messages[Q + "intake"] = [_peeked(SUBMIT), _peeked(SUBMIT, arrived=NOW - 1000)]
    queues.missing.add(Q + "error")
    rows = client.get("/api/queues").json()
    assert [r["key"] for r in rows] == ["intake", "validate", "adjudicate", "result", "error"]
    assert rows[0] == {"key": "intake", "path": Q + "intake", "exists": True, "count": 2, "oldest_age_sec": 30.0}
    assert rows[1]["count"] == 0 and rows[1]["oldest_age_sec"] is None
    assert rows[4] == {"key": "error", "path": Q + "error", "exists": False, "count": None, "oldest_age_sec": None}


def test_queue_messages_are_decoded(client, queues):
    queues.messages[Q + "intake"] = [_peeked(SUBMIT), _peeked(b"XXXX", label="junk")]
    body = client.get("/api/queues/intake/messages").json()
    assert (body["key"], body["path"], body["count"]) == ("intake", Q + "intake", 2)
    good, bad = body["messages"]
    assert good["type_name"] == "ClaimSubmit"
    assert good["correlation_id"] == "3f2a0000-0000-4000-8000-000000000001"
    assert good["size"] == 141
    assert good["header"]["body_length"] == 85
    assert good["body"]["claim_id"] == "CLM-1"
    assert good["hex"].startswith("48 43 43 4c 01 00 01 00 55")
    assert good["decode_error"] is None
    assert bad["body"] is None and bad["header"] is None
    assert "shorter than" in bad["decode_error"]
    assert bad["hex"] == "58 58 58 58"


def test_queue_messages_top_and_errors(client, queues):
    queues.messages[Q + "result"] = [_peeked(SUBMIT)] * 5
    assert len(client.get("/api/queues/result/messages?top=2").json()["messages"]) == 2
    assert client.get("/api/queues/result/messages?top=0").status_code == 422
    assert client.get("/api/queues/result/messages?top=101").status_code == 422
    assert client.get("/api/queues/nope/messages").status_code == 404
    queues.missing.add(Q + "error")
    assert client.get("/api/queues/error/messages").status_code == 404


# --- claims ------------------------------------------------------------------------------------------------

def test_claims_paging_and_order(client, sql):
    for i in range(30):
        add_claim(sql, f"CLM-{i:06d}", received=NOW - 100_000 + i)
    page1 = client.get("/api/claims?size=10").json()
    assert (page1["total"], page1["page"], page1["size"]) == (30, 1, 10)
    assert [c["claim_id"] for c in page1["items"]][:2] == ["CLM-000029", "CLM-000028"], "newest first"
    page3 = client.get("/api/claims?size=10&page=3").json()
    assert page3["items"][-1]["claim_id"] == "CLM-000000"
    assert client.get("/api/claims?size=10&page=4").json()["items"] == []
    assert client.get("/api/claims?size=201").status_code == 422
    assert client.get("/api/claims?page=0").status_code == 422


def test_claims_filters(client, sql):
    day = 86_400_000
    add_claim(sql, "CLM-A", status="ADJUDICATED", validated=NOW, adjudicated=NOW, received=NOW - 3 * day)
    add_claim(sql, "CLM-B", status="REJECTED", reject_code="V005", validated=NOW, received=NOW - day)
    add_claim(sql, "CLM-C", payer="SELF", patient="P-1005", correlation_id="aaaaaaaa-0000-4000-8000-00000000000c")

    def ids(query: str) -> list[str]:
        return sorted(c["claim_id"] for c in client.get("/api/claims" + query).json()["items"])

    assert ids("?status=rejected") == ["CLM-B"], "case-insensitive"
    assert ids("?payer=SELF") == ["CLM-C"]
    assert ids("?q=clm-a") == ["CLM-A"]
    assert ids("?q=P-1005") == ["CLM-C"]
    assert ids("?q=AAAAAAAA") == ["CLM-C"], "correlation IDs are stored lower-case"
    # NOW is 2026-11-06 21:20 UTC: CLM-C was received that day, CLM-B on 11-05, CLM-A on 11-03
    assert ids("?from=2026-11-05") == ["CLM-B", "CLM-C"]
    assert ids("?to=2026-11-05") == ["CLM-A", "CLM-B"], "'to' includes that whole day"
    assert ids("?from=2026-11-03&to=2026-11-03") == ["CLM-A"]
    assert client.get("/api/claims?from=11/06/2026").status_code == 422


def test_claim_list_has_paid_amount_once_adjudicated(client, sql):
    add_claim(sql, "CLM-000001", status="ADJUDICATED", validated=NOW, adjudicated=NOW)
    add_claim(sql, "CLM-000002", status="VALIDATED", validated=NOW)
    sql.execute("INSERT INTO adjudications VALUES ('CLM-000001', 12000, 2500, 5000, 900, 3600, 8400, ?)", (NOW,))
    paid = {c["claim_id"]: c["paid_cents"] for c in client.get("/api/claims").json()["items"]}
    assert paid == {"CLM-000001": 3600, "CLM-000002": None}
    assert client.get("/api/claims?status=ADJUDICATED&payer=payer-a&q=000001").json()["total"] == 1, \
        "filters still work with the join"


def test_claim_detail(client, sql):
    add_claim(sql, "CLM-000123", status="ADJUDICATED", validated=NOW, adjudicated=NOW)
    sql.execute("INSERT INTO adjudications VALUES ('CLM-000123', 12000, 2500, 5000, 900, 3600, 8400, ?)", (NOW,))
    for t in ("RECEIVED", "FORWARDED", "VALIDATED", "ADJUDICATED", "RESULT_PUBLISHED"):
        sql.execute("INSERT INTO claim_events (claim_id, correlation_id, service, event_type, detail, event_utc) "
                    "VALUES ('CLM-000123', 'c', 'Intake', ?, NULL, ?)", (t, NOW))
    body = client.get("/api/claims/clm-000123").json()
    assert body["claim"]["status"] == "ADJUDICATED"
    assert body["adjudication"]["paid_cents"] == 3600
    assert [e["event_type"] for e in body["events"]] == \
        ["RECEIVED", "FORWARDED", "VALIDATED", "ADJUDICATED", "RESULT_PUBLISHED"]


def test_claim_detail_without_adjudication_and_unknown_claim(client, sql):
    add_claim(sql, "CLM-R", status="REJECTED", reject_code="V004", validated=NOW)
    body = client.get("/api/claims/CLM-R").json()
    assert body["adjudication"] is None and body["events"] == []
    assert client.get("/api/claims/CLM-NOPE").status_code == 404


# --- POST /api/claims (demo) -----------------------------------------------------------------------------------

CLAIM_JSON = {"patient_id": "P-1001", "provider_npi": "1234567893", "payer_code": "PAYER-A",
              "service_date": "20261101", "cpt_code": "99213", "icd10_code": "J06.9", "units": 1,
              "billed_amount_cents": 15000}


def test_submit_sends_a_section_4_claim_submit_to_intake(client, queues):
    r = client.post("/api/claims", json={**CLAIM_JSON, "claim_id": "CLM-777"})
    assert r.status_code == 202
    corr = r.json()["correlation_id"]
    assert r.json()["claim_id"] == "CLM-777"
    [(path, body, label, corr_bytes, app_specific)] = queues.sent
    assert (path, label, app_specific) == (Q + "intake", "ClaimSubmit", 1)
    assert corr_bytes == codec.correlation_bytes(corr)
    d = codec.decode(body)
    assert d.error is None and d.type_name == "ClaimSubmit"
    assert d.header is not None and (d.header["correlation_id"], d.header["created_utc"]) == (corr, NOW)
    assert d.body == {**CLAIM_JSON, "claim_id": "CLM-777"}


def test_submit_generates_claim_and_correlation_ids(client, queues):
    given = str(uuid.uuid4())
    a = client.post("/api/claims", json=CLAIM_JSON).json()
    b = client.post("/api/claims", json={**CLAIM_JSON, "correlation_id": given.upper()}).json()
    assert re.fullmatch(r"CLM-\d{6}", a["claim_id"]), "rule V001 format, so the Validator accepts it"
    assert uuid.UUID(a["correlation_id"])
    assert b["correlation_id"] == given, "normalized to lower-case GUID text"


def test_generated_claim_id_avoids_stored_claims(client, sql, queues, monkeypatch):
    import random

    add_claim(sql, "CLM-000001")
    picks = iter([1, 1, 2])
    monkeypatch.setattr(random, "randrange", lambda _n: next(picks))
    assert client.post("/api/claims", json=CLAIM_JSON).json()["claim_id"] == "CLM-000002"


def test_submit_passes_business_errors_through(client, queues):
    """units 0 and an unknown CPT are Intake's / the Validator's business: still sent."""
    r = client.post("/api/claims", json={**CLAIM_JSON, "units": 0, "cpt_code": "99999"})
    assert r.status_code == 202
    assert len(queues.sent) == 1


@pytest.mark.parametrize("change", [
    {"claim_id": "C" * 21},
    {"cpt_code": "992135"},
    {"patient_id": "P-1001é"},
    {"units": 70000},
    {"correlation_id": "not-a-guid"},
    {"unexpected": 1},
    {"billed_amount_cents": None},
])
def test_submit_rejects_what_cannot_be_encoded(client, queues, change):
    r = client.post("/api/claims", json={**CLAIM_JSON, **change})
    assert r.status_code == 422
    assert queues.sent == []


def test_submit_without_the_intake_queue_is_503(client, queues):
    queues.missing.add(Q + "intake")
    assert client.post("/api/claims", json=CLAIM_JSON).status_code == 503


# --- stats -----------------------------------------------------------------------------------------------------

def test_stats(client, sql):
    minute = 60_000
    # adjudicated 2, 10 and 40 minutes ago; latencies 1 s, 2 s, 3 s
    for i, (ago, latency) in enumerate([(2, 1000), (10, 2000), (40, 3000)]):
        done = NOW - ago * minute
        add_claim(sql, f"CLM-A{i}", status="ADJUDICATED", received=done - latency, validated=done, adjudicated=done)
    add_claim(sql, "CLM-R1", status="REJECTED", reject_code="V005", validated=NOW - minute)
    add_claim(sql, "CLM-R2", status="REJECTED", reject_code="V004", validated=NOW - 2 * 86_400_000,
              received=NOW - 2 * 86_400_000)
    add_claim(sql, "CLM-N", status="RECEIVED")

    s = client.get("/api/stats").json()
    assert s["generated_utc"] == NOW
    assert s["by_status"]["all"] == {"ADJUDICATED": 3, "REJECTED": 2, "RECEIVED": 1}
    assert s["by_status"]["today"] == {"ADJUDICATED": 3, "REJECTED": 1, "RECEIVED": 1}
    assert s["throughput"]["last_5_min"] == {"completed": 2, "per_minute": 0.4}
    assert s["throughput"]["last_15_min"]["completed"] == 3
    assert s["throughput"]["last_60_min"] == {"completed": 4, "per_minute": 0.07}
    assert s["latency"] == {"count": 3, "avg_ms": 2000, "p95_ms": 3000}
    assert s["rejections"] == {"finished": 5, "rejected": 2, "rate": 0.4, "by_code": {"V004": 1, "V005": 1}}


def test_stats_on_an_empty_database(client):
    s = client.get("/api/stats").json()
    assert s["by_status"] == {"all": {}, "today": {}}
    assert s["latency"] == {"count": 0, "avg_ms": None, "p95_ms": None}
    assert s["rejections"]["rate"] == 0.0


# --- errors --------------------------------------------------------------------------------------------------

def test_errors_show_raw_bytes_as_hex(client, sql):
    for i, svc in enumerate(["Intake", "Validator", "Intake"]):
        sql.execute("INSERT INTO error_log (service, queue, msmq_message_id, error_code, detail, raw_body, "
                    "created_utc) VALUES (?, 'q', 'm', 'BAD_ENVELOPE', 'd', ?, ?)", (svc, bytes([i, 0xFF]), NOW))
    page = client.get("/api/errors").json()
    assert page["total"] == 3
    assert [e["raw_hex"] for e in page["items"]] == ["02 ff", "01 ff", "00 ff"], "newest first"
    assert "raw_body" not in page["items"][0]
    assert page["items"][0]["raw_size"] == 2
    intake = client.get("/api/errors?service=Intake&size=1&page=2").json()
    assert (intake["total"], [e["raw_hex"] for e in intake["items"]]) == (2, ["00 ff"])


# --- reference ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("kind", "key", "first"), [
    ("patients", "patient_id", "P-1001"),
    ("providers", "npi", None),
    ("plans", "plan_code", None),
    ("fees", "cpt_code", None),
])
def test_reference_data(client, sql, kind, key, first):
    table = {"patients": "patients", "providers": "providers", "plans": "payer_plans", "fees": "fee_schedule"}[kind]
    rows = client.get(f"/api/reference/{kind}").json()
    assert len(rows) == sql.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 0
    assert key in rows[0]
    if first:
        assert rows[0][key] == first


def test_unknown_reference_kind(client):
    assert client.get("/api/reference/claims").status_code == 404


# --- CORS and OpenAPI ---------------------------------------------------------------------------------------------

def test_cors_allows_the_angular_dev_server(client):
    r = client.get("/api/health", headers={"Origin": "http://localhost:4240"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:4240"
    r = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_openapi_lists_every_section_8_endpoint(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {
        "/api/health", "/api/services", "/api/queues", "/api/queues/{key}/messages", "/api/claims",
        "/api/claims/{claim_id}", "/api/stats", "/api/errors", "/api/reference/{kind}",
        "/api/files", "/api/files/{file_id}"}
    assert set(paths["/api/claims"]) == {"get", "post"}
    assert set(paths["/api/files"]) == {"get", "post"}
