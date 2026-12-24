"""A private sandbox for running one service exe: temporary queues, a seeded database
and a config.ini that names them. The real claims.* queues and C:\\ProgramData are
never touched, and using the sandbox proves the service honors its config.ini.
"""
from __future__ import annotations

import signal
import sqlite3
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from conftest import SCHEMA_SQL, SEED_SQL, apply_sql, open_db
from cpp_tools import exe, hcqtool

ROLES = ("intake", "validate", "adjudicate", "result", "error")


def msmq_running() -> bool:
    return "RUNNING" in subprocess.run(["sc", "query", "MSMQ"], capture_output=True, text=True).stdout


def wait_until(predicate, timeout: float = 10.0, interval: float = 0.1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(f"condition not met within {timeout}s")


@dataclass
class ServiceEnv:
    root: Path
    extra_ini: str = ""
    queues: dict[str, str] = field(default_factory=dict)

    @property
    def db(self) -> Path:
        return self.root / "claims.db"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def config(self) -> Path:
        return self.root / "config.ini"

    def create(self) -> ServiceEnv:
        if not msmq_running():
            pytest.skip("MSMQ service is not running")
        tag = uuid.uuid4().hex[:8]
        self.queues = {role: f".\\private$\\hctest.svc-{role}.{tag}" for role in ROLES}
        for q in self.queues.values():
            hcqtool("create", q)
        con = open_db(self.db)
        apply_sql(con, SCHEMA_SQL, SEED_SQL)
        con.close()
        self.write_config()
        return self

    def write_config(self, extra_ini: str | None = None) -> None:
        if extra_ini is not None:
            self.extra_ini = extra_ini
        self.config.write_text(
            "[common]\n"
            f"db_path = {self.db}\nlog_dir = {self.logs}\nlog_level = DEBUG\nheartbeat_sec = 1\n"
            "[queues]\n" + "".join(f"{role} = {q}\n" for role, q in self.queues.items()) + self.extra_ini,
            encoding="utf-8",
        )

    def hooked_config(self, name: str, hooks: str) -> Path:
        """A copy of config.ini with [test_hooks] enabled plus `hooks` (key = value lines), for
        one service of a multi-service sandbox (the others keep the plain config.ini)."""
        path = self.root / f"config.{name}.ini"
        path.write_text(self.config.read_text(encoding="utf-8") + "\n[test_hooks]\nenabled = true\n" + hooks,
                        encoding="utf-8")
        return path

    def cleanup(self) -> None:
        for q in self.queues.values():
            hcqtool("delete", q, check=False)

    # --- database ---------------------------------------------------------------------------

    def sql(self, statement: str, params: tuple = ()) -> list[sqlite3.Row]:
        con = open_db(self.db)
        try:
            return con.execute(statement, params).fetchall()
        finally:
            con.close()

    def heartbeat(self, service: str):
        rows = self.sql("SELECT * FROM service_heartbeats WHERE service_name = ?", (service,))
        return rows[0] if rows else None


class ConsoleService:
    """`<exe> --console --config <sandbox config>`, output to a temp file (never a pipe that fills up)."""

    def __init__(self, name: str, env: ServiceEnv, *extra_args: str, config: Path | None = None) -> None:
        self.name = name
        self.out = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(
            [str(exe(name)), "--console", "--config", str(config or env.config), *extra_args],
            stdin=subprocess.DEVNULL, stdout=self.out, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )

    def output(self) -> str:
        self.out.seek(0)
        return self.out.read().decode("utf-8", errors="replace")

    def stop(self, timeout: float = 5.0) -> int:
        self.proc.send_signal(signal.CTRL_BREAK_EVENT)
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            raise AssertionError(f"{self.name} did not stop within {timeout:g} s of Ctrl+Break") from None
        finally:
            self.out.close()
