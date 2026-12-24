"""The services as real Windows services: installed, started and stopped through the Service Control Manager, one on
each runtime. Needs Administrator (CI's Windows runners have it); skipped otherwise. Each test installs under a name of
its own and removes it afterwards."""

from __future__ import annotations

import ctypes
import json
import shutil
import subprocess
import uuid
import winreg
from collections.abc import Iterator
from pathlib import Path

import pytest
from harness import Service, free_port, runtime_env, wait_until
from msmq import Queues

pytestmark = [
    pytest.mark.windows_service,
    pytest.mark.skipif(not ctypes.windll.shell32.IsUserAnAdmin(),
                       reason="installing a Windows service needs Administrator"),
]


def sc(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["sc.exe", *args], capture_output=True, text=True)


def state(name: str) -> str:
    out = sc("query", name).stdout
    return next((line.split()[-1] for line in out.splitlines() if "STATE" in line), "MISSING")


class InstalledService(Service):
    """A Service whose process the SCM owns: started and stopped with sc.exe, not by the suite."""

    def __init__(self, name: str, data: Path, record: str, msmq: str) -> None:
        super().__init__(name, data, record, msmq)
        self.service_name = f"HarborSuite{name}{uuid.uuid4().hex[:6]}"

    def install(self) -> None:
        # sc.exe wants "binPath=" and its value as separate tokens, so the command line is written out by hand;
        # quotes inside the value are escaped as \".
        bin_path = " ".join(f'\\"{a}\\"' if " " in a else a for a in self.args(reset=True, options={}))
        result = subprocess.run(f'sc.exe create {self.service_name} binPath= "{bin_path}" start= demand',
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stdout
        root = runtime_env().get("DOTNET_ROOT")
        if root and not shutil.which("dotnet"):   # a per-user runtime: LocalSystem has to be told where it is
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                 rf"SYSTEM\CurrentControlSet\Services\{self.service_name}", 0, winreg.KEY_SET_VALUE)
            winreg.SetValueEx(key, "Environment", 0, winreg.REG_MULTI_SZ, [f"DOTNET_ROOT={root}"])
            winreg.CloseKey(key)

    def start_service(self) -> None:
        assert sc("start", self.service_name).returncode == 0
        wait_until(lambda: state(self.service_name) == "RUNNING", timeout=30, what="RUNNING")
        wait_until(lambda: self._answers(), timeout=30, what="/health")

    def _answers(self) -> bool:
        try:
            return self.get("/health").status == 200
        except OSError:
            return False

    def stop_service(self) -> None:
        sc("stop", self.service_name)
        wait_until(lambda: state(self.service_name) == "STOPPED", timeout=30, what="STOPPED")

    def remove(self) -> None:
        if state(self.service_name) == "RUNNING":
            self.stop_service()
        sc("delete", self.service_name)


@pytest.fixture
def installed(built: None, tmp_path: Path, msmq_prefix: str) -> Iterator:
    made: list[InstalledService] = []

    def _install(name: str, record: str) -> InstalledService:
        svc = InstalledService(name, tmp_path / name, record, msmq_prefix)
        svc.port = free_port()
        made.append(svc)
        svc.install()
        svc.start_service()
        return svc

    yield _install
    for svc in made:
        svc.remove()


@pytest.mark.parametrize(("name", "record", "runtime"), [
    ("DocumentIntake", "intake.json", ".NET 8."),
    ("PremiumScheduler", "scheduler.json", ".NET 8."),
    ("NotificationRelay", "relay.json", ".NET 10."),
    ("ServiceMonitor", "monitor.json", ".NET 10."),
])
def test_runs_under_the_service_control_manager(installed, name: str, record: str, runtime: str) -> None:
    svc = installed(name, record)
    health = svc.get("/health").json()
    assert health["mode"] == "service" and health["framework"].startswith(runtime)
    svc.stop_service()
    stops = svc.activity("stop")
    assert stops and stops[-1]["detail"]["mode"] == "service"


def test_an_installed_intake_files_documents_and_the_monitor_sees_it(installed, start) -> None:
    intake = installed("DocumentIntake", "intake.json")
    doc = {"claim_id": "CL-10002", "policy_id": "HM-4002", "doc_type": "police_report", "pages": 2}
    (intake.data / "inbox" / "report.json").write_text(json.dumps(doc))
    wait_until(lambda: intake.get("/api/stats").json()["accepted"] == 1, what="the document to be filed")

    monitor = start("ServiceMonitor", targets=f"scm=scm:{intake.service_name},http={intake.url}", interval_ms=200)
    wait_until(lambda: monitor.get("/api/status").json()["overall"] == "ok", what="both checks up")
    intake.stop_service()
    wait_until(lambda: monitor.get("/api/status").json()["targets"] == {"scm": "down", "http": "down"},
               what="both checks to see the stop")


def test_an_installed_intake_shares_its_queues_with_other_accounts(installed, queues: Queues) -> None:
    """The service runs as LocalSystem and makes its queues; the suite, another account, sends and receives on them."""
    intake = installed("DocumentIntake", "intake.json")
    assert intake.get("/api/queues").json()["msmq"] == "on"
    doc = {"claim_id": "CL-10002", "policy_id": "HM-4002", "doc_type": "police_report", "pages": 2}
    sent = queues.send("documents", doc, label="report.json")
    wait_until(lambda: intake.get("/api/stats").json()["accepted"] == 1, what="the queued document to be filed")
    [outcome] = queues.collect("documents.outcomes", 1)
    assert (outcome.correlation_id, outcome.json()["status"]) == (sent, "accepted")
