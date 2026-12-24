"""Integration tests for the UI launchers: scripts/Start-UI.ps1 and its Start-UI.bat and
start-ui.sh wrappers in the repository root."""
from __future__ import annotations

import shutil
import socket
import subprocess
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from conftest import AUT_DIR, SCRIPTS_DIR

pytestmark = pytest.mark.integration

REPO = AUT_DIR
SCRIPT = SCRIPTS_DIR / "Start-UI.ps1"
UI_BUILD = AUT_DIR / "ui" / "dist" / "claimsui" / "browser" / "index.html"
VENV_PY = REPO / ".venv" / "Scripts" / "python.exe"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def busy_port() -> Iterator[int]:
    """A port something else is already listening on."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        yield int(s.getsockname()[1])


def get(url: str) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=3) as r:
        return r.status, r.read().decode("utf-8", errors="replace")


def kill_tree(proc: subprocess.Popen[bytes]) -> None:
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    proc.wait(10)


def run_ps(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), *args],
                          capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def test_busy_port_fails_fast_and_names_the_owner(busy_port):
    started = time.monotonic()
    r = run_ps("-Port", str(busy_port), "-NoBrowser")
    assert r.returncode == 1
    assert f"port {busy_port} is already in use" in r.stdout
    assert "python" in r.stdout.lower(), "names the process holding the port"
    assert time.monotonic() - started < 30, "fails before any install or build"


def test_invalid_port_is_refused():
    r = run_ps("-Port", "0", "-NoBrowser")
    assert r.returncode != 0
    assert "Port" in r.stdout + r.stderr


def test_bat_wrapper_passes_options_and_exit_code(busy_port):
    r = subprocess.run(["cmd", "/c", str(REPO / "Start-UI.bat"), "-Port", str(busy_port), "-NoBrowser"],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert f"port {busy_port} is already in use" in r.stdout
    assert r.returncode == 1


def git_bash() -> Path | None:
    """Git Bash (next to git.exe). Not plain `bash`: on Windows that is often WSL's, which
    cannot run Windows programs with Windows paths."""
    git = shutil.which("git")
    if git is None:
        return None
    for root in Path(git).resolve().parents[:2]:
        candidate = root / "bin" / "bash.exe"
        if candidate.is_file():
            return candidate
    return None


@pytest.mark.skipif(git_bash() is None, reason="Git Bash not found")
def test_sh_wrapper_passes_options_and_exit_code(busy_port):
    script = (REPO / "start-ui.sh").as_posix()
    r = subprocess.run([str(git_bash()), script, "-Port", str(busy_port), "-NoBrowser"],
                       capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert f"port {busy_port} is already in use" in r.stdout
    assert r.returncode == 1


@pytest.mark.skipif(not UI_BUILD.is_file(), reason="UI not built (npm run build in ui)")
@pytest.mark.skipif(not VENV_PY.is_file(), reason=".venv not created (Start-UI.ps1 creates it)")
@pytest.mark.timeout(120)
def test_launches_the_api_serving_the_ui(tmp_path: Path):
    """Without a database the UI still opens; the API says why (health database = error)."""
    port = free_port()
    config = tmp_path / "config.ini"
    config.write_text(f"[common]\ndb_path = {tmp_path / 'missing.db'}\n", encoding="utf-8")
    proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-Port", str(port), "-NoBrowser", "-Config", str(config)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 60
        while True:
            try:
                status, body = get(base + "/")
                break
            except OSError:
                if proc.poll() is not None or time.monotonic() > deadline:
                    out = proc.stdout.read().decode(errors="replace") if proc.stdout else ""
                    pytest.fail(f"Start-UI.ps1 did not serve {base} (exit {proc.poll()}):\n{out}")
                time.sleep(0.5)
        assert status == 200 and "<app-root" in body, "the UI's index.html"
        assert "<app-root" in get(base + "/claims/CLM-000123")[1], "deep links reach the Angular router"
        _, health = get(base + "/api/health")
        assert '"database":"error' in health.replace(" ", "")
    finally:
        kill_tree(proc)
