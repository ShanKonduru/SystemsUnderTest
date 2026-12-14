"""Fixtures: build the services once, then start each test's services fresh from seed data, in their own folders."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import EXES, PREFIXES, ROOT, Service  # noqa: E402

RECORDS = {"DocumentIntake": "intake.json", "PremiumScheduler": "scheduler.json",
           "NotificationRelay": "relay.json", "ServiceMonitor": "monitor.json"}


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--no-build", action="store_true", help="use the existing bin\\ builds")
    parser.addoption("--catching", metavar="DEFECT", help="run only the tests marked catches(DEFECT)")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    defect = config.getoption("--catching")
    if not defect:
        return
    keep = [i for i in items if any(defect in m.args for m in i.iter_markers("catches"))]
    config.hook.pytest_deselected(items=[i for i in items if i not in keep])
    items[:] = keep


@pytest.fixture(scope="session")
def built(request: pytest.FixtureRequest) -> None:
    if not request.config.getoption("--no-build"):
        subprocess.run(["cmd", "/c", str(ROOT / "build.bat")], check=True, capture_output=True)
    for exe in EXES.values():
        assert exe.exists(), f"{exe} is missing: run build.bat"


@pytest.fixture
def start(built: None, tmp_path: Path) -> Iterator[Callable[..., Service]]:
    """start("DocumentIntake", poll_ms=200) → a running service on a free port, from seed data."""
    running: list[Service] = []

    def _start(name: str, **options: Any) -> Service:
        svc = Service(name, tmp_path / name, RECORDS[name], **options)
        running.append(svc)
        return svc.start()

    yield _start
    for svc in running:
        svc.stop()


def pytest_report_header(config: pytest.Config) -> str:
    defects = ", ".join(f"{p}_DEFECTS={os.environ[p + '_DEFECTS']}" for p in PREFIXES.values()
                        if os.environ.get(p + "_DEFECTS"))
    return f"Harbor Mutual Windows services in {ROOT / 'bin'}; defects: {defects or 'none'}"
