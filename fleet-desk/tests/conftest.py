"""Fixtures: build the app once, then launch it fresh from seed data for every test, in its own folders.

Planted defects reach the app through the environment (FLEETDESK_DEFECTS), which the app reads itself; the suite never
looks at them. tools\\defect_matrix.py uses that to run the suite against each buggy build.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from screens import EXE, FleetDesk  # noqa: E402


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--release", default="v1", help="UI release to launch (the suite's locators are v1's)")
    parser.addoption("--no-build", action="store_true", help="use the existing bin\\FleetDesk.exe")
    parser.addoption("--catching", metavar="DEFECT", help="run only the tests marked catches(DEFECT)")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    defect = config.getoption("--catching")
    if not defect:
        return
    keep = [i for i in items if any(defect in m.args for m in i.iter_markers("catches"))]
    config.hook.pytest_deselected(items=[i for i in items if i not in keep])
    items[:] = keep


@pytest.fixture(scope="session")
def exe(request: pytest.FixtureRequest) -> Path:
    if not request.config.getoption("--no-build"):
        subprocess.run(["cmd", "/c", str(ROOT / "build.bat")], check=True, capture_output=True)
    assert EXE.exists(), f"{EXE} is missing: run build.bat"
    return EXE


@pytest.fixture
def desk(exe: Path, tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[FleetDesk]:
    app = FleetDesk(tmp_path, release=request.config.getoption("--release"))
    try:
        app.start()        # inside the try: a launch that fails must not leave the app running
        yield app
    finally:
        app.stop()


@pytest.fixture
def signed_in(desk: FleetDesk) -> FleetDesk:
    """Signed in as agent, on the main window (fleet F-100)."""
    return desk.signed_in()


def pytest_report_header(config: pytest.Config) -> str:
    defects = os.environ.get("FLEETDESK_DEFECTS") or "none"
    return f"Fleet Desk {EXE} release={config.getoption('--release')} defects={defects}"
