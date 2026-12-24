"""Service Monitor (.NET 10): watches HTTP targets and Windows services, raises and resolves alerts."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from harness import Service, wait_until
from msmq import Queues


class FakeTarget:
    """A service stand-in whose /health is up, down, slow or hung, switchable while the monitor watches it."""

    def __init__(self, mode: str = "up") -> None:
        self.mode = mode
        target = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - the http.server API
                if target.mode == "hang":
                    time.sleep(30)
                    return
                if target.mode == "slow":
                    time.sleep(0.6)
                ok = target.mode in ("up", "slow")
                body = b'{"status":"running"}' if ok else b'{"status":"broken"}'
                self.send_response(200 if ok else 500)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fakes() -> Iterator[list[FakeTarget]]:
    made: list[FakeTarget] = []
    yield made
    for f in made:
        f.close()


def fake(fakes: list[FakeTarget], mode: str) -> FakeTarget:
    f = FakeTarget(mode)
    fakes.append(f)
    return f


def target(svc: Service, name: str) -> dict:
    return next(t for t in svc.get("/api/targets").json() if t["name"] == name)


def watch(start, **targets: str) -> Service:
    spec = ",".join(f"{k}={v}" for k, v in targets.items())
    return start("ServiceMonitor", targets=spec, interval_ms=200, timeout_ms=500, slow_ms=400)


def test_health_reports_a_net10_service(start, fakes) -> None:
    monitor = watch(start, a=fake(fakes, "up").url)
    health = monitor.get("/health").json()
    assert health["service_name"] == "HarborServiceMonitor"
    assert health["framework"].startswith(".NET 10.")
    wait_until(lambda: monitor.get("/api/status").json()["overall"] == "ok", what="overall ok")


def test_it_watches_the_real_services_on_both_runtimes(start) -> None:
    intake = start("DocumentIntake")
    relay = start("NotificationRelay")
    monitor = watch(start, intake=intake.url, relay=relay.url)
    status = wait_until(lambda: (s := monitor.get("/api/status").json())["overall"] == "ok" and s, what="both up")
    assert status["targets"] == {"intake": "up", "relay": "up"}


@pytest.mark.catches("alert_on_first_failure")
def test_an_alert_opens_on_the_third_failure_in_a_row(start, fakes) -> None:
    monitor = watch(start, flaky=fake(fakes, "down").url)
    [alert] = wait_until(lambda: monitor.get("/api/alerts?open=true").json(), what="an alert")
    assert (alert["id"], alert["target"], alert["failures"]) == ("ALR-0001", "flaky", 3)


@pytest.mark.catches("never_resolves")
def test_an_alert_resolves_when_the_target_is_back(start, fakes) -> None:
    flaky = fake(fakes, "down")
    monitor = watch(start, flaky=flaky.url)
    wait_until(lambda: monitor.get("/api/alerts?open=true").json(), what="an alert")
    flaky.mode = "up"
    wait_until(lambda: target(monitor, "flaky")["state"] == "up", what="the target to be up")
    time.sleep(0.3)
    [alert] = monitor.get("/api/alerts").json()
    assert alert["resolved_at"] is not None
    assert monitor.get("/api/status").json() == {"overall": "ok", "targets": {"flaky": "up"}, "open_alerts": 0}


@pytest.mark.catches("slow_counts_as_up")
def test_a_slow_target_is_degraded(start, fakes) -> None:
    monitor = start("ServiceMonitor", targets=f"slow={fake(fakes, 'slow').url}", interval_ms=200, timeout_ms=3000,
                    slow_ms=400)
    t = wait_until(lambda: (t := target(monitor, "slow"))["state"] != "unknown" and t, what="a check")
    assert t["state"] == "degraded" and t["latency_ms"] >= 400
    assert monitor.get("/api/status").json()["overall"] == "degraded"


@pytest.mark.catches("no_check_timeout")
def test_a_hung_target_does_not_stall_the_others(start, fakes) -> None:
    monitor = watch(start, hung=fake(fakes, "hang").url, fine=fake(fakes, "up").url)
    time.sleep(4)
    hung, fine = target(monitor, "hung"), target(monitor, "fine")
    assert (hung["state"], hung["error"]) == ("down", "timeout")
    assert fine["state"] == "up" and fine["checks"] >= 4


def test_alerts_are_sent_through_the_relay(start, fakes) -> None:
    relay = start("NotificationRelay", poll_ms=100)
    flaky = fake(fakes, "down")
    monitor = start("ServiceMonitor", targets=f"flaky={flaky.url}", interval_ms=200, timeout_ms=500,
                    relay_url=relay.url)
    wait_until(lambda: monitor.get("/api/alerts").json() and monitor.get("/api/alerts").json()[0]["notices"],
               what="the down notice")
    flaky.mode = "up"
    [alert] = wait_until(lambda: (a := monitor.get("/api/alerts").json()) and len(a[0]["notices"]) == 2 and a,
                         what="the up-again notice")
    down, up = (relay.get(f"/api/messages/{m}").json() for m in alert["notices"])
    assert down["to"] == "ops@harbormutual.example" and down["status"] == "delivered"
    assert "Subject: [CRITICAL] flaky is down" in (relay.data / down["outbox"]).read_text()
    assert "Subject: [RESOLVED] flaky is up again" in (relay.data / up["outbox"]).read_text()


def test_a_windows_service_that_is_not_installed_is_down(start) -> None:
    monitor = watch(start, ghost="scm:HarborNoSuchService")
    t = wait_until(lambda: (t := target(monitor, "ghost"))["state"] != "unknown" and t, what="a check")
    assert (t["state"], t["error"]) == ("down", "service not installed")


def test_bad_targets_are_refused_at_start() -> None:
    import subprocess

    from harness import EXES, runtime_env
    proc = subprocess.run([str(EXES["ServiceMonitor"]), "--targets", "x=ftp://nowhere", "--help"],
                          capture_output=True, text=True, env=runtime_env())
    assert proc.returncode == 2 and "--targets" in proc.stderr


# --- MSMQ: msmq: targets watch a queue's backlog; without --relay-url, notices go to <prefix>.notifications -------

@pytest.mark.catches("queue_backlog_ignored")
def test_a_queue_backlog_makes_its_target_degraded(start, queues: Queues) -> None:
    queues.create("billing.payments")
    monitor = start("ServiceMonitor", targets="payments=msmq:billing.payments", interval_ms=200, backlog_warn=3)
    wait_until(lambda: target(monitor, "payments")["state"] == "up", what="an empty queue to be up")
    for n in range(3):
        queues.send("billing.payments", {"invoice_id": f"INV-{n}", "amount": 1.0})
    t = wait_until(lambda: (t := target(monitor, "payments"))["messages"] == 3 and t, what="the backlog to be seen")
    assert (t["state"], t["error"]) == ("degraded", "3 messages waiting")
    queues.receive_all("billing.payments")
    wait_until(lambda: target(monitor, "payments")["state"] == "up", what="the drained queue to be up")


def test_a_missing_queue_is_down(start, queues: Queues) -> None:
    monitor = start("ServiceMonitor", targets="ghost=msmq:no.such.queue", interval_ms=200)
    t = wait_until(lambda: (t := target(monitor, "ghost"))["state"] != "unknown" and t, what="a check")
    assert (t["state"], t["error"]) == ("down", "queue not found")


def test_without_a_relay_url_alerts_go_through_the_relays_queue(start, fakes, queues: Queues) -> None:
    relay = start("NotificationRelay", poll_ms=100)
    flaky = fake(fakes, "down")
    monitor = start("ServiceMonitor", targets=f"flaky={flaky.url}", interval_ms=200, timeout_ms=500)
    wait_until(lambda: (a := monitor.get("/api/alerts").json()) and a[0]["queued_notices"], what="the down notice")
    flaky.mode = "up"
    [alert] = wait_until(lambda: (a := monitor.get("/api/alerts").json()) and len(a[0]["queued_notices"]) == 2 and a,
                         what="the up-again notice")
    assert alert["notices"] == []
    sent = wait_until(lambda: len(m := relay.get("/api/messages?status=delivered").json()) == 2 and m,
                      what="both notices delivered")
    assert [m["queue_message_id"] for m in sent] == alert["queued_notices"]
    assert "Subject: [CRITICAL] flaky is down" in (relay.data / sent[0]["outbox"]).read_text()
    assert "Subject: [RESOLVED] flaky is up again" in (relay.data / sent[1]["outbox"]).read_text()
