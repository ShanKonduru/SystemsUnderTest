"""Document Intake (.NET 8): claim documents dropped into the inbox, filed against the seed claims."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from harness import Service, wait_until
from msmq import Queues

ESTIMATE = {"claim_id": "CL-10001", "policy_id": "HM-4001", "doc_type": "estimate", "pages": 3, "amount": 4250.00}


@pytest.fixture
def intake(start) -> Service:
    return start("DocumentIntake", poll_ms=200)


def drop(svc: Service, name: str, doc: object) -> Path:
    """Writes the file as *.partial, then renames it: what a well-behaved writer does."""
    path = svc.data / "inbox" / name
    text = doc if isinstance(doc, str) else json.dumps(doc)
    path.with_name(name + ".partial").write_text(text, encoding="utf-8")
    path.with_name(name + ".partial").rename(path)
    return path


def filed(svc: Service, count: int) -> list[dict]:
    return wait_until(lambda: (d := svc.get("/api/documents").json()) and len(d) >= count and d,
                      what=f"{count} document(s) to be filed")


def test_health_reports_a_net8_service(intake: Service) -> None:
    health = intake.get("/health").json()
    assert health["service_name"] == "HarborDocumentIntake"
    assert health["framework"].startswith(".NET 8.")
    assert health["mode"] == "console"


def test_an_estimate_is_filed_with_a_receipt(intake: Service) -> None:
    drop(intake, "estimate.json", ESTIMATE)
    [doc] = filed(intake, 1)
    assert doc["id"] == "DOC-000001"
    assert doc["status"] == "accepted" and doc["needs_review"] is False
    assert doc["amount"] == 4250.00
    assert (intake.data / "processed" / "CL-10001" / "DOC-000001_estimate.json").exists()
    receipt = json.loads((intake.data / "receipts" / "DOC-000001.json").read_text())
    assert receipt["claim_id"] == "CL-10001"
    assert not any((intake.data / "inbox").iterdir())


@pytest.mark.parametrize(("name", "doc", "reason"), [
    ("scan.pdf", "%PDF-1.7", "unsupported_type"),
    ("broken.json", '{"claim_id": "CL-1', "malformed"),
    ("selfie.json", {**ESTIMATE, "doc_type": "selfie"}, "bad_doc_type"),
    ("pages.json", {**ESTIMATE, "pages": 201}, "bad_pages"),
    ("amount.json", {**ESTIMATE, "amount": 250000.01}, "bad_amount"),
    ("unknown.json", {**ESTIMATE, "claim_id": "CL-99999"}, "unknown_claim"),
    ("mismatch.json", {**ESTIMATE, "claim_id": "CL-10002"}, "policy_mismatch"),
])
def test_bad_documents_are_rejected_with_a_reason(intake: Service, name: str, doc: object, reason: str) -> None:
    drop(intake, name, doc)
    [entry] = filed(intake, 1)
    assert (entry["status"], entry["reason"]) == ("rejected", reason)
    assert (intake.data / "rejected" / f"DOC-000001_{name}").exists()
    assert (intake.data / "rejected" / "DOC-000001.reason.txt").read_text().strip() == reason


@pytest.mark.catches("review_threshold_exclusive")
def test_25000_or_more_needs_review(intake: Service) -> None:
    drop(intake, "a.json", {**ESTIMATE, "amount": 24999.99})
    drop(intake, "b.json", {**ESTIMATE, "amount": 25000.00, "pages": 4})
    docs = filed(intake, 2)
    assert {d["file"]: d["needs_review"] for d in docs} == {"a.json": False, "b.json": True}
    assert intake.get("/api/stats").json()["needs_review"] == 1


@pytest.mark.catches("closed_claim_accepted")
def test_a_closed_claim_takes_no_documents(intake: Service) -> None:
    drop(intake, "late.json", {**ESTIMATE, "claim_id": "CL-10003", "policy_id": "HM-4003"})
    [doc] = filed(intake, 1)
    assert (doc["status"], doc["reason"]) == ("rejected", "claim_closed")


@pytest.mark.catches("duplicate_by_name")
def test_duplicates_are_found_by_content_not_name(intake: Service) -> None:
    drop(intake, "first.json", ESTIMATE)
    filed(intake, 1)
    drop(intake, "copy-of-first.json", ESTIMATE)                     # same content, new name
    filed(intake, 2)
    drop(intake, "first.json", {**ESTIMATE, "doc_type": "invoice"})  # same name, new content
    docs = filed(intake, 3)
    assert [(d["file"], d["status"], d.get("duplicate_of")) for d in docs] == [
        ("first.json", "accepted", None),
        ("copy-of-first.json", "duplicate", "DOC-000001"),
        ("first.json", "accepted", None),
    ]


@pytest.mark.catches("partial_read")
def test_a_file_still_being_written_waits_for_its_writer(intake: Service) -> None:
    text = json.dumps(ESTIMATE)
    with open(intake.data / "inbox" / "slow.json", "w", encoding="utf-8") as writer:
        writer.write(text[:20])
        writer.flush()
        time.sleep(1.5)                                   # several scans while the writer holds the file
        assert intake.get("/api/documents").json() == []
        writer.write(text[20:])
    [doc] = filed(intake, 1)
    time.sleep(0.6)
    assert len(intake.get("/api/documents").json()) == 1
    assert doc["status"] == "accepted"


@pytest.mark.catches("backlog_ignored")
def test_files_waiting_before_the_start_are_filed(intake: Service) -> None:
    intake.stop()
    drop(intake, "overnight.json", ESTIMATE)
    intake.start(reset=False)
    [doc] = filed(intake, 1)
    assert doc["file"] == "overnight.json" and doc["status"] == "accepted"


def test_documents_can_be_queued_over_http(intake: Service) -> None:
    response = intake.post("/api/inbox/api-upload.json", raw=json.dumps({**ESTIMATE, "doc_type": "photo_set"}).encode())
    assert response.status == 202
    [doc] = filed(intake, 1)
    assert (doc["file"], doc["doc_type"], doc.get("amount")) == ("api-upload.json", "photo_set", None)
    assert intake.post("/api/inbox/..%5Cevil.json", raw=b"{}").status in (400, 404)


def test_a_stop_is_graceful_and_recorded(intake: Service) -> None:
    assert intake.stop() == 0
    kinds = [a["kind"] for a in intake.record()["activity"]]
    assert kinds[:2] == ["reset", "start"] and kinds[-1] == "stop"


def test_the_sandbox_needs_the_token(intake: Service) -> None:
    from harness import http
    assert http("POST", intake.url + "/sandbox/reset").status == 401
    assert intake.sandbox("POST", "/reset").status == 200


# --- MSMQ: <prefix>.documents in, <prefix>.documents.outcomes out ---------------------------------------------------

def test_its_queues_are_made_on_start_and_listed(intake: Service, queues: Queues) -> None:
    assert intake.get("/health").json()["msmq"] == "on"
    listed = intake.get("/api/queues").json()
    assert (listed["msmq"], listed["prefix"]) == ("on", queues.prefix)
    assert {q["name"]: (q["role"], q["path"], q["messages"]) for q in listed["queues"]} == {
        "documents": ("in", queues.path("documents"), 0),
        "documents.outcomes": ("out", queues.path("documents.outcomes"), 0),
    }
    assert queues.exists("documents") and queues.exists("documents.outcomes")


def test_a_queued_document_is_filed_and_answered(intake: Service, queues: Queues) -> None:
    sent = queues.send("documents", ESTIMATE, label="estimate.json")
    [doc] = filed(intake, 1)
    assert (doc["id"], doc["status"], doc["source"], doc["file"]) == ("DOC-000001", "accepted", "msmq", "estimate.json")
    assert doc["queue_message_id"] == sent
    assert (intake.data / "processed" / "CL-10001" / "DOC-000001_estimate.json").exists()
    [outcome] = queues.collect("documents.outcomes", 1)
    assert (outcome.label, outcome.correlation_id) == ("DOC-000001", sent)
    assert outcome.json()["status"] == "accepted" and outcome.json()["claim_id"] == "CL-10001"


@pytest.mark.catches("outcome_only_when_accepted")
def test_every_filed_document_gets_an_outcome(intake: Service, queues: Queues) -> None:
    queues.send("documents", ESTIMATE, label="estimate.json")
    queues.send("documents", {**ESTIMATE, "claim_id": "CL-10003", "policy_id": "HM-4003"}, label="closed.json")
    queues.send("documents", ESTIMATE, label="again.json")
    queues.send("documents", ESTIMATE | {"pages": 4}, label="..\\escape.json")
    drop(intake, "dropped.json", {**ESTIMATE, "doc_type": "selfie"})
    filed(intake, 5)
    outcomes = {m.json()["document_id"]: m.json() for m in queues.collect("documents.outcomes", 5)}
    by_file = {o["file"]: (o["status"], o.get("reason"), o["source"]) for o in outcomes.values()}
    assert by_file == {
        "estimate.json": ("accepted", None, "msmq"),
        "closed.json": ("rejected", "claim_closed", "msmq"),
        "again.json": ("duplicate", "duplicate", "msmq"),
        "..\\escape.json": ("rejected", "bad_label", "msmq"),
        "dropped.json": ("rejected", "bad_doc_type", "inbox"),
    }
    assert not list(intake.data.parent.glob("escape.json"))


def test_documents_queued_while_it_is_stopped_are_filed_on_start(intake: Service, queues: Queues) -> None:
    intake.stop()
    sent = queues.send("documents", ESTIMATE, label="estimate.json")
    intake.start(reset=False)
    [doc] = filed(intake, 1)
    assert doc["queue_message_id"] == sent
    assert queues.depth("documents") == 0


def test_a_reset_empties_the_queues_it_owns(intake: Service, queues: Queues) -> None:
    queues.send("documents", ESTIMATE, label="estimate.json")
    filed(intake, 1)
    wait_until(lambda: queues.depth("documents.outcomes") == 1, what="the outcome")
    assert intake.sandbox("POST", "/reset").status == 200
    assert queues.depth("documents.outcomes") == 0
    assert intake.get("/api/documents").json() == []


def test_without_msmq_it_still_files_dropped_documents(start) -> None:
    intake = start("DocumentIntake", poll_ms=200, msmq="off")
    assert intake.get("/health").json()["msmq"] == "off"
    assert intake.get("/api/queues").json()["msmq"] == "off"
    drop(intake, "estimate.json", ESTIMATE)
    assert filed(intake, 1)[0]["status"] == "accepted"
