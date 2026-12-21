"""Every PowerShell script in scripts parses (safety net for scripts that only run
elevated, so a typo is caught on any machine and in CI, not at install time)."""
from __future__ import annotations

import subprocess

import pytest

from conftest import SCRIPTS_DIR

SCRIPTS = sorted(SCRIPTS_DIR.glob("*.ps1"))

PARSE = (
    "$errs = $null; $tokens = $null; "
    "[void][System.Management.Automation.Language.Parser]::ParseFile('{path}', [ref]$tokens, [ref]$errs); "
    "$errs | ForEach-Object {{ $_.Extent.StartLineNumber.ToString() + ': ' + $_.Message }}"
)


def test_scripts_found():
    names = {p.name for p in SCRIPTS}
    assert {"Install-Services.ps1", "Uninstall-Services.ps1", "Start-All.ps1", "Stop-All.ps1"} <= names


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_script_parses(script):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PARSE.format(path=script)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "", f"{script.name} has syntax errors:\n{r.stdout}"
