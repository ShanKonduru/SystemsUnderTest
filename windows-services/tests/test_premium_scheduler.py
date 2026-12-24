"""Premium Scheduler (.NET 8): the nightly billing run over the seed policies (today 2026-11-03)."""

from __future__ import annotations

import json

import pytest
from harness import Service, wait_until
from msmq import Queues


@pytest.fixture
def scheduler(start) -> Service:
    return start("PremiumScheduler", lead_days=30)


def manual_run(svc: Service) -> dict:
    response = svc.post("/api/runs")
    assert response.status == 201
    return response.json()


def invoices(svc: Service, run_id: str) -> dict[str, dict]:
    return {i["id"]: i for i in svc.get(f"/api/invoices?run_id={run_id}").json()}


def test_health_reports_a_net8_service(scheduler: Service) -> None:
    health = scheduler.get("/health").json()
    assert health["service_name"] == "HarborPremiumScheduler"
    assert health["framework"].startswith(".NET 8.")
    assert health["now"].startswith("2026-11-03T01:00")


def test_a_run_issues_the_installments_falling_due(scheduler: Service) -> None:
    run = manual_run(scheduler)
    assert run["trigger"] == "manual" and run["day"] == "2026-11-03"
    issued = invoices(scheduler, run["id"])
    assert {k: (v["due_date"], v["amount"]) for k, v in issued.items() if v["kind"] == "installment"} == {
        "INV-HM-2001-11": ("2026-11-30", 100.00),
        "INV-HM-2002-04": ("2026-11-20", 600.00),
        "INV-HM-2003-12": ("2026-11-25", 83.37),
        "INV-HM-2005-09": ("2026-11-24", 125.00),
        "INV-HM-2006-02": ("2026-11-27", 980.00),
    }
    saved = json.loads((scheduler.data / "invoices" / "INV-HM-2002-04.json").read_text())
    assert saved["amount"] == 600.00 and saved["status"] == "open"


@pytest.mark.catches("month_end_drift")
def test_a_month_end_start_stays_on_the_last_day(scheduler: Service) -> None:
    schedule = scheduler.get("/api/policies/HM-2001/schedule?count=12").json()
    assert [s["due_date"] for s in schedule][1:4] == ["2026-02-28", "2026-03-31", "2026-04-30"]
    issued = invoices(scheduler, manual_run(scheduler)["id"])
    assert issued["INV-HM-2001-11"]["due_date"] == "2026-11-30"


@pytest.mark.catches("remainder_dropped")
def test_a_term_adds_up_to_the_annual_premium(scheduler: Service) -> None:
    schedule = scheduler.get("/api/policies/HM-2003/schedule").json()
    assert round(sum(s["amount"] for s in schedule), 2) == 1000.00
    assert invoices(scheduler, manual_run(scheduler)["id"])["INV-HM-2003-12"]["amount"] == 83.37


@pytest.mark.catches("lapsed_policy_billed")
def test_a_lapsed_policy_is_not_billed(scheduler: Service) -> None:
    manual_run(scheduler)
    open_lapsed = scheduler.get("/api/invoices?policy_id=HM-2004&status=open").json()
    assert [i["id"] for i in open_lapsed] == ["INV-HM-2004-08"]


@pytest.mark.catches("late_fee_every_run")
def test_a_late_fee_is_charged_once(scheduler: Service) -> None:
    first = manual_run(scheduler)
    assert first["late_fees"] == ["INV-HM-2005-08-LF1"]
    second = manual_run(scheduler)
    assert second["late_fees"] == [] and second["invoices"] == []
    fees = [i for i in scheduler.get("/api/invoices?policy_id=HM-2005").json() if i["kind"] == "late_fee"]
    assert [(f["amount"], f["for_invoice"]) for f in fees] == [(15.00, "INV-HM-2005-08")]


def test_the_run_starts_at_two_in_the_morning(scheduler: Service) -> None:
    assert scheduler.get("/api/runs").json()["runs"] == []
    scheduler.set_clock("2026-11-03T01:59:58")
    runs = wait_until(lambda: scheduler.get("/api/runs").json()["runs"], timeout=8, what="the 02:00 run")
    assert [(r["trigger"], r["day"]) for r in runs] == [("scheduled", "2026-11-03")]
    assert scheduler.get("/api/runs").json()["last_scheduled_run"] == "2026-11-03"


@pytest.mark.catches("no_catch_up")
def test_a_run_missed_while_stopped_is_caught_up(scheduler: Service) -> None:
    scheduler.restart(clock="2026-11-04T09:00:00")      # down over the night of 3 to 4 November
    runs = wait_until(lambda: scheduler.get("/api/runs").json()["runs"], timeout=8, what="the catch-up run")
    assert [(r["trigger"], r["day"]) for r in runs] == [("catch_up", "2026-11-04")]


def test_a_payment_must_match_the_invoice(scheduler: Service) -> None:
    assert scheduler.post("/api/payments", {"invoice_id": "INV-HM-2005-08", "amount": 100.00}).status == 422
    paid = scheduler.post("/api/payments", {"invoice_id": "INV-HM-2005-08", "amount": 125.00})
    assert paid.status == 200 and paid.json()["status"] == "paid"
    assert scheduler.post("/api/payments", {"invoice_id": "INV-HM-2005-08", "amount": 125.00}).status == 409
    assert manual_run(scheduler)["late_fees"] == []


# --- MSMQ: <prefix>.billing.payments in; <prefix>.billing.invoices and the relay's <prefix>.notifications out -------

def test_a_run_sends_its_invoices_and_reminders_over_msmq(scheduler: Service, queues: Queues) -> None:
    run = manual_run(scheduler)
    feed = queues.collect("billing.invoices", 6)
    assert sorted(m.label for m in feed) == sorted(run["invoices"] + run["late_fees"])
    assert all(m.json()["id"] == m.label and m.json()["status"] == "open" for m in feed)
    reminders = queues.collect("notifications", 4)
    assert {m.label: (m.json()["template"], m.json()["to"], m.json()["data"]["amount"]) for m in reminders} == {
        "INV-HM-2001-11": ("payment_reminder", "ada.okafor@example.com", "100.00"),
        "INV-HM-2002-04": ("payment_reminder", "tunde.bello@example.com", "600.00"),
        "INV-HM-2003-12": ("payment_reminder", "mira.novak@example.com", "83.37"),
        "INV-HM-2005-09": ("payment_reminder", "lina.haddad@example.com", "125.00"),
    }   # HM-2006 has no e-mail on file, and a late fee gets no reminder
    assert scheduler.activity("run_published")[-1]["detail"] == {"run_id": run["id"], "invoices": 6, "reminders": 4}


@pytest.mark.catches("invoice_feed_resent")
def test_each_invoice_is_sent_to_the_feed_once(scheduler: Service, queues: Queues) -> None:
    first = manual_run(scheduler)
    second = manual_run(scheduler)
    assert (second["invoices"], second["late_fees"]) == ([], [])
    wait_until(lambda: queues.depth("billing.invoices") >= 6, what="the first run's invoices")
    labels = [m.label for m in queues.receive_all("billing.invoices")]
    assert sorted(labels) == sorted(first["invoices"] + first["late_fees"])


def test_payments_are_taken_from_the_queue(scheduler: Service, queues: Queues) -> None:
    queues.send("billing.payments", {"invoice_id": "INV-HM-2005-08", "amount": 125.00}, label="bank-0001")
    queues.send("billing.payments", {"invoice_id": "INV-HM-2004-08", "amount": 1.00})
    queues.send("billing.payments", {"invoice_id": "INV-HM-9999-01", "amount": 1.00})
    queues.send("billing.payments", {"invoice_id": "INV-HM-2005-08", "amount": 125.00})
    queues.send("billing.payments", "not json")
    pays = wait_until(lambda: len(p := scheduler.get("/api/payments").json()) == 5 and p, what="five payments")
    assert [(p["id"], p["status"], p.get("reason"), p["source"]) for p in pays] == [
        ("PAY-000001", "applied", None, "msmq"),
        ("PAY-000002", "refused", "wrong_amount", "msmq"),
        ("PAY-000003", "refused", "unknown_invoice", "msmq"),
        ("PAY-000004", "refused", "already_paid", "msmq"),
        ("PAY-000005", "refused", "malformed", "msmq"),
    ]
    [paid] = [i for i in scheduler.get("/api/invoices?policy_id=HM-2005").json() if i["id"] == "INV-HM-2005-08"]
    assert paid["status"] == "paid"
    assert queues.depth("billing.payments") == 0
    assert manual_run(scheduler)["late_fees"] == []
