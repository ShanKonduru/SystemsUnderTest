"""Fixtures: build the client once, start (or attach to) the server and twin once, then for every test reset both to
the seed and launch a fresh client.

Planted defects reach the server through the environment (PHARMACY_DEFECTS), which the spawned server reads itself;
the suite never looks at them. tools\\defect_matrix.py uses that to run the suite against each buggy build.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
sys.path.insert(0, str(ROOT))

from screens import PharmacyAssist, Services  # noqa: E402

EXE = PROJECT / "client" / "bin" / "PharmacyAssist.exe"
SERVICE_PYTHON = PROJECT / ".venv" / "Scripts" / "python.exe"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--release", default="v1", help="UI release to launch (the suite's locators are v1's)")
    parser.addoption("--no-build", action="store_true", help="use the existing client\\bin\\PharmacyAssist.exe")
    parser.addoption("--catching", metavar="DEFECT", help="run only the tests marked catches(DEFECT)")
    parser.addoption("--server-url", help="use a running server (e.g. the container: http://127.0.0.1:8600)")
    parser.addoption("--twin-url", default="http://127.0.0.1:8610", help="the running twin, with --server-url")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    defect = config.getoption("--catching")
    if not defect:
        return
    keep = [i for i in items if any(m.args == (defect,) for m in i.iter_markers("catches"))]
    config.hook.pytest_deselected(items=[i for i in items if i not in keep])
    items[:] = keep


@pytest.fixture(scope="session")
def exe(request: pytest.FixtureRequest) -> Path:
    if not request.config.getoption("--no-build"):
        subprocess.run(["cmd", "/c", str(PROJECT / "client" / "build.bat")], check=True, capture_output=True)
    assert EXE.exists(), f"{EXE} is missing: run client\\build.bat"
    return EXE


@pytest.fixture(scope="session")
def services(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Services]:
    url = request.config.getoption("--server-url")
    if url:
        yield Services.attach(url, request.config.getoption("--twin-url"))
        return
    assert SERVICE_PYTHON.exists(), f"{SERVICE_PYTHON} is missing: set up the service's .venv (see the README)"
    started = Services.spawn(tmp_path_factory.mktemp("services"), SERVICE_PYTHON)
    try:
        yield started
    finally:
        started.stop()


@pytest.fixture
def station(services: Services) -> Services:
    """The server and twin, back at the seed."""
    services.reset()
    return services


@pytest.fixture
def client(exe: Path, station: Services, tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[PharmacyAssist]:
    app = PharmacyAssist(exe, station.server_url, tmp_path / "client", release=request.config.getoption("--release"))
    try:
        app.start()        # inside the try: a launch that fails (e.g. on v2) must not leave the client running
        yield app
    finally:
        app.stop()


@pytest.fixture
def signed_in(client: PharmacyAssist) -> PharmacyAssist:
    """Signed in as Asha Patel (pharmacist), on the Dispense tab."""
    client.sign_in("apatel")
    client.wait_signed_in("Asha Patel")
    return client


def pytest_report_header(config: pytest.Config) -> str:
    defects = os.environ.get("PHARMACY_DEFECTS") or "none"
    return f"PharmacyAssist {EXE} release={config.getoption('--release')} defects={defects}"
