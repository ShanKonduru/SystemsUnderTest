"""The shared service skeleton running end to end (service host + config + logger +
ClaimStore + heartbeat), using the test-only hc_host_probe.exe.

Console-mode tests need no admin rights. The SCM test (install, start, stop,
uninstall) runs only from an elevated shell.
"""
from __future__ import annotations

import ctypes
import re
import signal
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest

from conftest import SCHEMA_SQL, apply_sql, open_db, sc_win32_exit_code
from cpp_tools import exe

pytestmark = pytest.mark.integration


def wait_until(predicate, timeout: float = 10.0, interval: float = 0.1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(f"condition not met within {timeout}s")


@pytest.fixture
def env(tmp_path: Path):
    """A private data folder: empty schema-only database plus a config.ini pointing at it."""
    db_path = tmp_path / "claims.db"
    con = open_db(db_path)
    apply_sql(con, SCHEMA_SQL)
    con.close()
    log_dir = tmp_path / "logs"
    config = tmp_path / "config.ini"
    config.write_text(
        "[common]\n"
        f"db_path = {db_path}\n"
        f"log_dir = {log_dir}\n"
        "log_level = DEBUG\n"
        "heartbeat_sec = 1\n",
        encoding="utf-8",
    )
    return {"db": db_path, "logs": log_dir, "config": config}


def heartbeat(db_path: Path):
    con = sqlite3.connect(db_path)
    try:
        con.row_factory = sqlite3.Row
        return con.execute("SELECT * FROM service_heartbeats WHERE service_name = 'HostProbe'").fetchone()
    finally:
        con.close()


def start_console(config: Path) -> subprocess.Popen:
    return subprocess.Popen(
        [str(exe("hc_host_probe")), "--console", "--config", str(config)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )


def stop_console(proc: subprocess.Popen, timeout: float = 5.0) -> int:
    proc.send_signal(signal.CTRL_BREAK_EVENT)
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise AssertionError("hc_host_probe did not stop within 5 s of Ctrl+Break (section 6: graceful stop)")


def test_console_run_heartbeats_and_stops_gracefully(env):
    proc = start_console(env["config"])
    try:
        first = wait_until(lambda: heartbeat(env["db"]))
        assert first["state"] == "RUNNING"
        assert first["pid"] == proc.pid
        # heartbeat_sec = 1: last_heartbeat_utc must advance while it runs
        wait_until(lambda: heartbeat(env["db"])["last_heartbeat_utc"] >= first["last_heartbeat_utc"] + 1000,
                   timeout=5)
    finally:
        rc = stop_console(proc)

    assert rc == 0, proc.stderr.read()
    final = heartbeat(env["db"])
    assert final["state"] == "STOPPED"
    assert final["started_utc"] == first["started_utc"]


def test_console_run_writes_log_file(env):
    proc = start_console(env["config"])
    try:
        wait_until(lambda: heartbeat(env["db"]))
    finally:
        stop_console(proc)
    log = (env["logs"] / "hostprobe.log").read_text(encoding="utf-8")
    assert "INFO  [HostProbe]" in log
    assert "started (pid" in log
    assert log.rstrip().endswith("stopped")


def test_missing_config_exits_with_error(tmp_path):
    r = subprocess.run([str(exe("hc_host_probe")), "--console", "--config", str(tmp_path / "nope.ini")],
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 3
    assert "cannot read config file" in r.stderr


def test_invalid_config_value_exits_with_error(env):
    env["config"].write_text("[common]\nheartbeat_sec = soon\n", encoding="utf-8")
    r = subprocess.run([str(exe("hc_host_probe")), "--console", "--config", str(env["config"])],
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 3
    assert "heartbeat_sec" in r.stderr


def test_unreachable_database_exits_with_error(env, tmp_path):
    env["config"].write_text(
        f"[common]\ndb_path = {tmp_path / 'no-such-dir' / 'claims.db'}\nlog_dir = {env['logs']}\n",
        encoding="utf-8")
    r = subprocess.run([str(exe("hc_host_probe")), "--console", "--config", str(env["config"])],
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 1
    assert "fatal" in (env["logs"] / "hostprobe.log").read_text(encoding="utf-8")


@pytest.mark.parametrize("args,code,text", [
    (["--help"], 0, "--console"),
    (["--bogus"], 2, "unknown option"),
    (["--console", "--install"], 2, "conflicting option"),
    ([], 2, "Not started by the Service Control Manager"),
])
def test_command_line(args, code, text):
    r = subprocess.run([str(exe("hc_host_probe")), *args], capture_output=True, text=True, timeout=15)
    assert r.returncode == code
    assert text in (r.stdout + r.stderr)


# --- Under the real Service Control Manager (admin only) ------------------------------------

def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def _sc(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["sc", *args], capture_output=True, text=True, timeout=30)


@pytest.mark.admin
@pytest.mark.skipif(not _is_admin(), reason="needs an elevated shell (installs a Windows service)")
def test_install_start_stop_uninstall_under_scm():
    probe = str(exe("hc_host_probe"))
    subprocess.run([probe, "--uninstall"], capture_output=True, timeout=30)  # leftovers from a failed run
    r = subprocess.run([probe, "--install"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    try:
        qc = _sc("qc", "HCHostProbe").stdout
        assert "AUTO_START" in qc and "LocalSystem" in qc and "MSMQ" in qc
        # Recovery (DESIGN.md section 11): restart after 5 s, 5 s, then every 30 s; reset after a day.
        qf = _sc("qfailure", "HCHostProbe").stdout
        assert "86400" in qf, qf
        # sc qfailure prints "RESTART -- Delay = 5000 milliseconds." per action.
        assert re.findall(r"RESTART -- Delay = (\d+)", qf) == ["5000", "5000", "30000"], qf
        assert "TRUE" in _sc("qfailureflag", "HCHostProbe").stdout, "a fatal error exit counts as a failure"

        assert _sc("start", "HCHostProbe").returncode == 0
        wait_until(lambda: "RUNNING" in _sc("query", "HCHostProbe").stdout, timeout=15)

        assert _sc("stop", "HCHostProbe").returncode == 0
        wait_until(lambda: "STOPPED" in _sc("query", "HCHostProbe").stdout, timeout=10)
        # Clean stop: exit code 0, not a service-specific error.
        query = _sc("query", "HCHostProbe").stdout
        assert sc_win32_exit_code(query) == 0, query
    finally:
        r = subprocess.run([probe, "--uninstall"], capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr
    assert "1060" in _sc("query", "HCHostProbe").stdout  # ERROR_SERVICE_DOES_NOT_EXIST


def _pid(service: str) -> int:
    out = _sc("queryex", service).stdout
    return int(next(line.split(":")[1] for line in out.splitlines() if line.strip().startswith("PID")))


@pytest.mark.admin
@pytest.mark.skipif(not _is_admin(), reason="needs an elevated shell (installs a Windows service)")
def test_scm_restarts_a_killed_service():
    """Section 11 "Recovery": a crash (here: TerminateProcess) is restarted by the SCM after 5 s."""
    probe = str(exe("hc_host_probe"))
    subprocess.run([probe, "--uninstall"], capture_output=True, timeout=30)
    r = subprocess.run([probe, "--install"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    try:
        assert _sc("start", "HCHostProbe").returncode == 0
        wait_until(lambda: "RUNNING" in _sc("query", "HCHostProbe").stdout, timeout=15)
        first = _pid("HCHostProbe")
        subprocess.run(["taskkill", "/F", "/PID", str(first)], capture_output=True, timeout=30)
        wait_until(lambda: "RUNNING" in _sc("query", "HCHostProbe").stdout and _pid("HCHostProbe") not in (0, first),
                   timeout=30, interval=0.5)
    finally:
        subprocess.run([probe, "--uninstall"], capture_output=True, timeout=30)
