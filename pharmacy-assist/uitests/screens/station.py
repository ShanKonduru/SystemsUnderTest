"""The back end a UI test runs against: the PharmacyAssist server and the digital twin of the station's hardware.

Two ways to get one:
- ``Services.spawn()`` starts both locally (``python -m pharmacy_assist twin|server`` with the service's own
  environment, ``..\\.venv``) on free ports, with their own data folders and sandbox tokens. Planted defects reach
  the server through ``PHARMACY_DEFECTS``, which this suite passes on and never looks at.
- ``Services.attach()`` uses ones already running, for example the containers of ``docker-compose.yml``
  (``--server-url``, ``--twin-url``; the tokens come from ``PHARMACY_SANDBOX_TOKEN`` and ``TWIN_SANDBOX_TOKEN``).

Either way the test acts on the hardware the way a person would, through the twin: a finger on the reader, a badge
tapped, a package scanned. And it checks outcomes against two independent records: the server's (on-hand counts)
and the twin's (what is really in the bins).
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PROJECT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def call(method: str, url: str, body: dict[str, Any] | None = None, token: str = "") -> Any:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("X-Sandbox-Token", token)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read() or b"{}")


class Services:
    def __init__(self, server_url: str, twin_url: str, server_token: str, twin_token: str,
                 processes: list[subprocess.Popen[bytes]] | None = None) -> None:
        self.server_url, self.twin_url = server_url.rstrip("/"), twin_url.rstrip("/")
        self.server_token, self.twin_token = server_token, twin_token
        self.processes = processes or []

    @classmethod
    def spawn(cls, data: Path, python: Path) -> Services:
        twin_port, server_port = _free_port(), _free_port()
        server_token, twin_token = secrets.token_hex(8), secrets.token_hex(8)
        env = {**os.environ, "TWIN_DATA": str(data / "twin"), "TWIN_SANDBOX_TOKEN": twin_token,
               "PHARMACY_DATA": str(data / "server"), "PHARMACY_SANDBOX_TOKEN": server_token,
               "PHARMACY_TWIN_URL": f"http://127.0.0.1:{twin_port}", "PHARMACY_TODAY": "2026-11-03",
               "PHARMACY_PASSWORD": "harbor"}
        log = (data / "services.log").open("ab")
        processes = [
            subprocess.Popen([str(python), "-m", "pharmacy_assist", role, "--port", str(port)],
                             cwd=PROJECT, env=env, stdout=log, stderr=log)
            for role, port in (("twin", twin_port), ("server", server_port))
        ]
        services = cls(f"http://127.0.0.1:{server_port}", f"http://127.0.0.1:{twin_port}", server_token, twin_token,
                       processes)
        services.wait_healthy()
        return services

    @classmethod
    def attach(cls, server_url: str, twin_url: str) -> Services:
        services = cls(server_url, twin_url, os.environ.get("PHARMACY_SANDBOX_TOKEN", ""),
                       os.environ.get("TWIN_SANDBOX_TOKEN", ""))
        services.wait_healthy()
        return services

    def wait_healthy(self, timeout: float = 20.0) -> None:
        deadline = time.monotonic() + timeout
        for url in (self.twin_url, self.server_url):
            while True:
                try:
                    call("GET", url + "/healthz")
                    break
                except (urllib.error.URLError, ConnectionError, TimeoutError):
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"{url} did not start (see services.log)") from None
                    time.sleep(0.2)

    def stop(self) -> None:
        for p in self.processes:
            p.terminate()
        for p in self.processes:
            p.wait(timeout=10)

    def reset(self) -> None:
        """Both back to the seed: full bins, closed and locked cabinets, no sessions, no dispenses."""
        call("POST", self.twin_url + "/sandbox/reset", {}, self.twin_token)
        call("POST", self.server_url + "/sandbox/reset", {}, self.server_token)

    # ── a person at the station ─────────────────────────────────────────────
    def finger(self, template: str) -> None:
        call("POST", self.twin_url + "/api/devices/fingerprint", {"template": template})

    def badge(self, uid: str) -> None:
        call("POST", self.twin_url + "/api/devices/rfid", {"uid": uid})

    def scan(self, code: str) -> None:
        call("POST", self.twin_url + "/api/devices/barcode", {"code": code})

    # ── the two records ─────────────────────────────────────────────────────
    def twin_state(self) -> dict[str, Any]:
        return call("GET", self.twin_url + "/api/state")

    def in_bin(self, bin_id: str) -> int:
        """What is really in the bin (the twin)."""
        return int(call("GET", self.twin_url + "/sandbox/status", token=self.twin_token)["counts"][bin_id])

    def on_record(self, bin_id: str) -> int:
        """What the server's system of record says is in the bin."""
        return int(call("GET", self.server_url + "/sandbox/status", token=self.server_token)["stock"][bin_id])

    def door(self, cabinet: str) -> str:
        return next(c["door"] for c in self.twin_state()["cabinets"] if c["id"] == cabinet)
