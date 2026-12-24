"""Integration tests for scripts/Check-Prereqs.ps1."""
from __future__ import annotations

import re

import pytest

from conftest import run_ps

pytestmark = pytest.mark.integration

LINE = re.compile(r"^\[(OK  |WARN|FAIL)\] (\S.*?)\s{2,}(.*)$")
EXPECTED_CHECKS = ["Windows (64-bit)", "Elevated shell", "MSMQ", "VS Build Tools (C++)", "CMake",
                   "Python 3.12+ (64-bit)", "Node.js", "Angular CLI 20", "SQLite CLI (optional)",
                   "Docker (Windows containers)"]


@pytest.fixture(scope="module")
def result():
    return run_ps("Check-Prereqs.ps1", timeout=180)


@pytest.fixture(scope="module")
def checks(result):
    found = {}
    for line in result.stdout.splitlines():
        m = LINE.match(line)
        if m:
            found[m.group(2).strip()] = m.group(1).strip()
    return found


def test_reports_every_check(checks):
    assert list(checks) == EXPECTED_CHECKS


def test_exit_code_matches_failures(result, checks):
    has_fail = "FAIL" in checks.values()
    assert result.returncode == (1 if has_fail else 0), result.stdout


def test_later_step_items_are_never_fail(checks):
    """A missing global Angular CLI, Docker mode or SQLite CLI must not block steps 0-9
    (Node.js is required from step 9 on: the UI is built and tested with it)."""
    for name in ("Elevated shell", "Angular CLI 20", "SQLite CLI (optional)",
                 "Docker (Windows containers)"):
        assert checks[name] in ("OK", "WARN"), name


@pytest.mark.devbox
def test_this_machine_meets_required_prereqs(result):
    """The developer machine itself must be ready for the build."""
    assert result.returncode == 0, result.stdout
