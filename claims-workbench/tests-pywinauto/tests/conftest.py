"""Fixtures: launch the app fresh from seed data for every test, in its own folders.

Planted defects reach the app through the environment (WORKBENCH_DEFECTS), which the app reads itself; the suite
never looks at them. ..\\tools\\defect_matrix.mjs uses that to run the suite against each buggy build.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from screens import ELECTRON, Workbench  # noqa: E402


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--release", default="v1", help="UI release to launch (the suite's locators are v1's)")
    parser.addoption("--catching", metavar="DEFECT", help="run only the tests marked catches(DEFECT)")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    defect = config.getoption("--catching")
    if not defect:
        return
    keep = [i for i in items if any(defect in m.args for m in i.iter_markers("catches"))]
    config.hook.pytest_deselected(items=[i for i in items if i not in keep])
    items[:] = keep


@pytest.fixture
def wb(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Workbench]:
    app = Workbench(tmp_path, release=request.config.getoption("--release"))
    try:
        app.start()        # inside the try: a launch that fails must not leave the app running
        yield app
    finally:
        app.stop()


def pytest_report_header(config: pytest.Config) -> str:
    defects = os.environ.get("WORKBENCH_DEFECTS") or "none"
    return f"Claims Workbench {ELECTRON} release={config.getoption('--release')} defects={defects}"
