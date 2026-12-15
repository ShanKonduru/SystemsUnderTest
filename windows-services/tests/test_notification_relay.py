"""Notification Relay (.NET 10): e-mail and SMS from the queue folder and the API."""

from __future__ import annotations

import json

import pytest
from harness import Service, wait_until
from msmq import Queues

REMINDER = {"template": "payment_reminder", "to": "ada.okafor@example.com",
            "data": {"name": "Ada Okafor", "amount": "100.00", "policy_id": "HM-2001", "due_date": "2026-11-30"}}
SMS = {"template": "payment_reminder_sms", "to": "+15550100123",
       "data": {"amount": "100.00", "policy_id": "HM-2001", "due_date": "2026-11-30"}}


@pytest.fixture
def relay(start) -> Service:
    return start("NotificationRelay", poll_ms=100, retry_base_ms=100)


def send(svc: Service, request: dict) -> dict:
    return svc.post("/api/messages", request).json()


def message(svc: Service, msg_id: str) -> dict:
    return svc.get(f"/api/messages/{msg_id}").json()


def settled(svc: Service, msg_id: str, *statuses: str, timeout: float = 10) -> dict:
    return wait_until(lambda: (m := message(svc, msg_id))["status"] in statuses and m,
                      timeout=timeout, what=f"{msg_id} to be {'/'.join(statuses)}")


def test_health_reports_a_net10_service(relay: Service) -> None:
    health = relay.get("/health").json()
    assert health["service_name"] == "HarborNotificationRelay"
    assert health["framework"].startswith(".NET 10.")


def test_an_email_is_rendered_and_delivered(relay: Service) -> None:
    msg = send(relay, REMINDER)
    assert (msg["id"], msg["status"], msg["attempts"]) == ("MSG-000001", "delivered", 1)
    eml = (relay.data / msg["outbox"]).read_text()
    assert "To: ada.okafor@example.com" in eml
    assert "Subject: Your Harbor Mutual payment of 100.00 is due on 2026-11-30" in eml
    assert "Dear Ada Okafor," in eml


def test_queue_files_are_taken_too(relay: Service) -> None:
    queue = relay.data / "queue"
    (queue / "reminder.json.partial").write_text(json.dumps(REMINDER))
    (queue / "reminder.json.partial").rename(queue / "reminder.json")
    (queue / "junk.json").write_text("not json")
    wait_until(lambda: len(relay.get("/api/messages").json()) == 2, what="two queue files")
    by_source = {m["source"]: m for m in relay.get("/api/messages").json()}
    assert by_source["reminder.json"]["status"] == "delivered"
    assert (by_source["junk.json"]["status"], by_source["junk.json"]["reason"]) == ("rejected", "malformed")
    assert not (queue / "reminder.json").exists()
    assert (relay.data / "rejected" / f"{by_source['junk.json']['id']}_junk.json").exists()


@pytest.mark.parametrize(("change", "reason"), [
    ({"template": "no_such_template"}, "unknown_template"),
    ({"to": "ada.okafor"}, "bad_recipient"),
    ({"data": {"name": "Ada"}}, "missing_variable"),
])
def test_bad_requests_are_refused(relay: Service, change: dict, reason: str) -> None:
    response = relay.post("/api/messages", {**REMINDER, **change})
    assert response.status == 422
    assert response.json()["reason"] == reason


@pytest.mark.catches("quiet_hours_off_by_one")
def test_sms_wait_for_the_end_of_quiet_hours(relay: Service) -> None:
    relay.set_clock("2026-11-03T21:30:00")
    msg = send(relay, SMS)
    assert (msg["status"], msg["deliver_after"]) == ("deferred", "2026-11-04T08:00:00")
    assert send(relay, REMINDER)["status"] == "delivered"          # e-mail has no quiet hours
    relay.set_clock("2026-11-04T07:59:59")
    sent = settled(relay, msg["id"], "delivered")
    assert sent["delivered_at"] >= "2026-11-04T08:00:00"


@pytest.mark.catches("deferred_lost_on_restart")
def test_a_deferred_sms_survives_a_restart(relay: Service) -> None:
    relay.set_clock("2026-11-03T22:00:00")
    msg = send(relay, SMS)
    assert msg["status"] == "deferred"
    relay.restart(clock="2026-11-04T08:00:01")
    assert settled(relay, msg["id"], "delivered")["attempts"] == 1


@pytest.mark.catches("sms_segments_160")
def test_a_long_sms_is_sent_in_153_character_parts(relay: Service) -> None:
    prefix = "Harbor Mutual: claim CL-10001: "
    note = "x" * (310 - len(prefix))                                # 310 characters: 3 parts of up to 153
    msg = send(relay, {"template": "claim_update_sms", "to": "+15550100123",
                       "data": {"claim_id": "CL-10001", "note": note}})
    assert msg["segments"] == 3
    lines = (relay.data / msg["outbox"]).read_text().splitlines()
    assert [line[:5] for line in lines[1:]] == ["(1/3)", "(2/3)", "(3/3)"]


@pytest.mark.catches("optout_case_sensitive")
def test_opted_out_recipients_get_nothing(relay: Service) -> None:
    msg = send(relay, {**REMINDER, "to": "Opted.Out@Example.COM"})
    assert (msg["status"], msg["reason"]) == ("suppressed", "opted_out")
    assert send(relay, {**SMS, "to": "+15550100999"})["status"] == "suppressed"
    assert not (relay.data / "outbox" / "email").exists()


def test_a_refused_attempt_is_retried(relay: Service) -> None:
    relay.sandbox("POST", "/gateway", {"refuse": {"ada.okafor@example.com": 1}})
    msg = send(relay, REMINDER)
    assert msg["status"] == "retrying"
    assert settled(relay, msg["id"], "delivered")["attempts"] == 2


@pytest.mark.catches("retry_forever")
def test_after_three_refusals_the_message_is_dead_lettered(relay: Service) -> None:
    relay.sandbox("POST", "/gateway", {"refuse": {"ada.okafor@example.com": 5}})
    msg = send(relay, REMINDER)
    dead = settled(relay, msg["id"], "dead", "delivered")
    assert (dead["status"], dead["attempts"], dead["reason"]) == ("dead", 3, "gateway_failed")
    assert (relay.data / "deadletter" / f"{msg['id']}.json").exists()


# --- MSMQ: <prefix>.notifications in, <prefix>.notifications.dead out --------------------------------------------

def test_requests_on_the_notifications_queue_are_sent(relay: Service, queues: Queues) -> None:
    sent = queues.send("notifications", REMINDER, label="reminder")
    [msg] = wait_until(lambda: relay.get("/api/messages").json(), what="the queued request")
    msg = settled(relay, msg["id"], "delivered")
    assert (msg["source"], msg["queue_message_id"]) == ("msmq", sent)
    assert "Dear Ada Okafor," in (relay.data / msg["outbox"]).read_text()
    assert queues.depth("notifications") == 0


@pytest.mark.catches("poison_message_blocks_queue")
def test_a_request_that_is_not_json_does_not_block_the_queue(relay: Service, queues: Queues) -> None:
    queues.send("notifications", "<reminder>not json</reminder>", label="poison")
    queues.send("notifications", REMINDER)
    msgs = wait_until(lambda: len(m := relay.get("/api/messages").json()) == 2 and m, what="both requests")
    assert [(m["status"], m.get("reason")) for m in msgs] == [("rejected", "malformed"), ("delivered", None)]
    assert (relay.data / "rejected" / f"{msgs[0]['id']}_msmq.json").read_text() == "<reminder>not json</reminder>"
    assert queues.depth("notifications") == 0


def test_a_dead_message_is_queued_for_operations_too(relay: Service, queues: Queues) -> None:
    relay.sandbox("POST", "/gateway", {"refuse": {"ada.okafor@example.com": 5}})
    msg = send(relay, REMINDER)
    settled(relay, msg["id"], "dead")
    [dead] = queues.collect("notifications.dead", 1)
    assert dead.label == msg["id"]
    assert (dead.json()["status"], dead.json()["attempts"]) == ("dead", 3)


def test_the_schedulers_reminders_reach_customers_through_the_relay(start, queues: Queues) -> None:
    relay = start("NotificationRelay", poll_ms=100)
    scheduler = start("PremiumScheduler", lead_days=30)
    assert scheduler.post("/api/runs").status == 201
    sent = wait_until(lambda: len(m := relay.get("/api/messages?status=delivered").json()) == 4 and m,
                      what="four reminders")
    assert sorted(m["to"] for m in sent) == ["ada.okafor@example.com", "lina.haddad@example.com",
                                             "mira.novak@example.com", "tunde.bello@example.com"]
    assert {m["source"] for m in sent} == {"msmq"}
