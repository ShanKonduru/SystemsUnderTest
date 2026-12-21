"""Helpers for integration tests that drive the C++ executables in services/build."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from conftest import AUT_DIR

BUILD_CONFIG = os.environ.get("HC_BUILD_CONFIG", "Release")
# HC_BIN_DIR wins: Coverage-Services.ps1 points it at instrumented copies of the executables.
_DEFAULT_BIN = AUT_DIR / "services" / "build" / BUILD_CONFIG / "bin"
BIN_DIR = Path(os.environ["HC_BIN_DIR"]) if os.environ.get("HC_BIN_DIR") else _DEFAULT_BIN


def exe(name: str) -> Path:
    path = BIN_DIR / f"{name}.exe"
    if not path.is_file():
        pytest.skip(f"{path.name} not built; run scripts\\Build-Services.ps1 first")
    return path


def hcqtool(*args: str, check: bool = True, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    result = subprocess.run([str(exe("hcqtool")), *args], capture_output=True, text=True, timeout=timeout)
    if check and result.returncode != 0:
        raise AssertionError(f"hcqtool {' '.join(args)} failed ({result.returncode}): {result.stderr}")
    return result


def hcqtool_json(*args: str) -> dict | None:
    return json.loads(hcqtool(*args).stdout)
