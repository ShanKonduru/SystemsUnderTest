"""Install-Services.ps1, Start-All.ps1, Stop-All.ps1, Uninstall-Services.ps1 (section 11).

Without admin rights only the refusal is tested. The full cycle (install, start,
stop, re-install, uninstall) needs an elevated shell and touches the real SCM, so it
is marked 'admin'. It leaves the machine as it found it: no Harbor services
installed afterwards, unless they were installed before (then the test is skipped).
"""
from __future__ import annotations

import ctypes
import subprocess

import pytest

from conftest import SCRIPTS_DIR, run_ps, sc_win32_exit_code
from cpp_tools import exe

pytestmark = pytest.mark.integration

SCRIPTS = ["Install-Services.ps1", "Uninstall-Services.ps1", "Start-All.ps1", "Stop-All.ps1"]
ALL = ("HarborClaimFileIngest", "HarborClaimIntake", "HarborClaimValidator", "HarborClaimAdjudicator")
EXES = ("ClaimFileIngestSvc", "ClaimIntakeSvc", "ClaimValidatorSvc", "ClaimAdjudicatorSvc")


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def _sc(*args: str) -> str:
    return subprocess.run(["sc", *args], capture_output=True, text=True, timeout=30).stdout


@pytest.mark.skipif(_is_admin(), reason="checks the refusal in a non-elevated shell")
@pytest.mark.parametrize("script", SCRIPTS)
def test_scripts_refuse_to_run_without_admin(script):
    r = run_ps(script)
    assert r.returncode != 0
    assert "needs an elevated shell" in (r.stdout + r.stderr)


def test_service_list_matches_section_11():
    """The scripts' service table is the section 11 table."""
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
         f". '{SCRIPTS_DIR / 'HarborClaimServices.ps1'}'; "
         "$HarborClaimServices | ForEach-Object { $_.Name + '=' + $_.Exe }"],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == [
        "HarborClaimFileIngest=ClaimFileIngestSvc.exe",
        "HarborClaimIntake=ClaimIntakeSvc.exe",
        "HarborClaimValidator=ClaimValidatorSvc.exe",
        "HarborClaimAdjudicator=ClaimAdjudicatorSvc.exe",
    ]


@pytest.mark.admin
@pytest.mark.msmq
@pytest.mark.skipif(not _is_admin(), reason="needs an elevated shell (installs Windows services)")
def test_install_start_stop_reinstall_uninstall():
    for name in EXES:
        exe(name)  # skips if not built
    installed = [name for name in ALL if "1060" not in _sc("query", name)]
    if installed:
        pytest.skip(f"{installed} already installed; not touching an existing installation")

    try:
        r = run_ps("Install-Services.ps1")
        assert r.returncode == 0, r.stderr
        for name, exe_name in zip(ALL, (e + ".exe" for e in EXES), strict=True):
            qc = _sc("qc", name)
            assert "AUTO_START" in qc and "LocalSystem" in qc and "MSMQ" in qc and exe_name in qc, qc

        r = run_ps("Start-All.ps1")
        assert r.returncode == 0, r.stderr
        for name in ALL:
            assert "RUNNING" in _sc("query", name)
        started = [line.split()[0] for line in r.stdout.splitlines() if line.strip().endswith("running")]
        assert started == list(reversed(ALL)), "last stage first; the file drop starts last"

        r = run_ps("Install-Services.ps1")  # re-run while running: re-registers cleanly
        assert r.returncode == 0, r.stderr

        r = run_ps("Start-All.ps1")
        assert r.returncode == 0, r.stderr
        r = run_ps("Stop-All.ps1")
        assert r.returncode == 0, r.stderr
        stopped = [line.split()[0] for line in r.stdout.splitlines() if line.strip().endswith("stopped")]
        assert stopped == list(ALL), "front door first: the file drop stops before Intake"
        for name in ALL:
            assert "STOPPED" in _sc("query", name)
            query = _sc("query", name)
            assert sc_win32_exit_code(query) == 0, query
    finally:
        r = run_ps("Uninstall-Services.ps1")
        assert r.returncode == 0, r.stderr
    for name in ALL:
        assert "1060" in _sc("query", name)  # ERROR_SERVICE_DOES_NOT_EXIST

    r = run_ps("Uninstall-Services.ps1")  # safe to re-run
    assert r.returncode == 0, r.stderr
