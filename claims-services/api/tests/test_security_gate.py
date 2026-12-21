"""The security static analysis gate for the monitoring API (docs/Solution-Overview.html section 6).

claimsapi is installed in a client environment: it must pass the Bandit security rules (Ruff's S rules),
and the rules must stay on in this project's configuration.
"""
from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

API = Path(__file__).resolve().parents[1]


def test_the_security_rules_are_on() -> None:
    lint = tomllib.loads((API / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["ruff"]["lint"]
    assert "S" in lint["select"]
    # Only tests may be exempt, never the shipped package.
    for pattern, codes in lint.get("per-file-ignores", {}).items():
        if any(c.startswith("S") for c in codes):
            assert "test" in pattern, f"{pattern} turns security rules off outside the tests"


def test_the_shipped_code_passes_the_security_rules() -> None:
    done = subprocess.run([sys.executable, "-m", "ruff", "check", "--no-cache", "--select", "S",
                           "--config", str(API / "pyproject.toml"), "claimsapi"],
                          cwd=API, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
