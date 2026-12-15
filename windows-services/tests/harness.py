"""Starts a service as a console process (the same code path the Service Control Manager runs) and talks to it over
HTTP, the way any black-box client would. Planted defects reach the service through its own environment variable
(INTAKE_DEFECTS...), inherited from the suite's environment; the suite never looks at them."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin"
TOKEN = "suite-token"

EXES = {
    "DocumentIntake": BIN / "DocumentIntake" / "HarborDocumentIntake.exe",
    "PremiumScheduler": BIN / "PremiumScheduler" / "HarborPremiumScheduler.exe",
    "NotificationRelay": BIN / "NotificationRelay" / "HarborNotificationRelay.exe",
    "ServiceMonitor": BIN / "ServiceMonitor" / "HarborServiceMonitor.exe",
}
PREFIXES = {"DocumentIntake": "INTAKE", "PremiumScheduler": "SCHEDULER",
            "NotificationRelay": "RELAY", "ServiceMonitor": "MONITOR"}


def runtime_env() -> dict[str, str]:
    """The services are framework-dependent: point them at a per-user runtime when dotnet isn't on the PATH."""
    env = dict(os.environ)
    if not shutil.which("dotnet") and "DOTNET_ROOT" not in env:
        user = Path.home() / ".dotnet"
        if (user / "dotnet.exe").exists():
            env["DOTNET_ROOT"] = str(user)
    return env


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until(check: Callable[[], Any], timeout: float = 10.0, interval: float = 0.1, what: str = "condition") -> Any:
    """Polls until check() returns something truthy, and returns it."""
    deadline = time.monotonic() + timeout
    while True:
        value = check()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout:.0f} s waiting for {what}")
        time.sleep(interval)


class Response:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.text = body.decode("utf-8")

    def json(self) -> Any:
        return json.loads(self.text)


def http(method: str, url: str, body: Any = None, headers: dict[str, str] | None = None,
         raw: bytes | None = None, timeout: float = 10.0) -> Response:
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
    if data is not None and raw is None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return Response(resp.status, resp.read())
    except urllib.error.HTTPError as e:
        return Response(e.code, e.read())


class Service:
    """One service process with its own data folder, port and MSMQ queue prefix ("off": no MSMQ)."""

    def __init__(self, name: str, data: Path, record: str, msmq: str = "off", **options: Any) -> None:
        self.name = name
        self.msmq = msmq
        self.exe = EXES[name]
        self.data = data
        self.record_file = data / record
        self.port = free_port()
        self.options = options
        self.proc: subprocess.Popen[bytes] | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def args(self, reset: bool, options: dict[str, Any]) -> list[str]:
        args = [str(self.exe), "--data", str(self.data), "--port", str(self.port), "--sandbox-token", TOKEN,
                "--msmq", self.msmq]
        for key, value in options.items():
            args += [f"--{key.replace('_', '-')}", str(value)]
        return args + (["--reset"] if reset else [])

    def start(self, reset: bool = True, **overrides: Any) -> Service:
        options = {**self.options, **overrides}
        log = open(self.data.parent / f"{self.data.name}-console.log", "ab")  # the process keeps writing to it
        self.data.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(self.args(reset, options), env=runtime_env(), stdout=log, stderr=log)
        def up() -> bool:
            if self.proc and self.proc.poll() is not None:
                raise AssertionError(f"{self.name} exited with {self.proc.returncode}; see {log.name}")
            try:
                return self.get("/health").status == 200
            except OSError:
                return False
        wait_until(up, timeout=30, what=f"{self.name} to answer /health")
        return self

    def stop(self) -> int | None:
        """Graceful stop (the same path as a service stop), then the exit code."""
        if not self.proc or self.proc.poll() is not None:
            return self.proc.returncode if self.proc else None
        try:
            self.sandbox("POST", "/shutdown")
            return self.proc.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()
            return self.proc.wait(timeout=10)

    def restart(self, **overrides: Any) -> Service:
        self.stop()
        return self.start(reset=False, **overrides)

    def get(self, path: str) -> Response:
        return http("GET", self.url + path)

    def post(self, path: str, body: Any = None, raw: bytes | None = None) -> Response:
        return http("POST", self.url + path, body=body, raw=raw)

    def sandbox(self, method: str, path: str, body: Any = None) -> Response:
        return http(method, self.url + "/sandbox" + path, body=body, headers={"X-Sandbox-Token": TOKEN})

    def set_clock(self, now: str) -> None:
        assert self.sandbox("POST", "/clock", {"now": now}).status == 200

    def record(self) -> dict[str, Any]:
        """The system of record, read from disk (it is rewritten atomically)."""
        for _ in range(50):
            try:
                return json.loads(self.record_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                time.sleep(0.05)
        raise AssertionError(f"cannot read {self.record_file}")

    def activity(self, kind: str) -> list[dict[str, Any]]:
        return [a for a in self.record()["activity"] if a["kind"] == kind]
