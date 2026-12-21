"""No client, vendor or payer brand names in claims-services: it belongs to the fictitious Harbor Mutual.

The names are built from pieces so this file does not contain them either.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from conftest import AUT_DIR

FORBIDDEN = [
    "Fin" + "Thrive",
    "Inno" + "minds",
    "B" + "CBS",
    "Aet" + "na",
    "Medi" + "care",
    "AET" + "-",
    "MCR" + "-B",
]
PATTERN = re.compile("|".join(re.escape(n) for n in FORBIDDEN), re.IGNORECASE)

SKIP_DIRS = {"node_modules", "build", "third_party", ".venv", ".angular", "dist", "__pycache__", ".pytest_cache",
             ".ruff_cache", ".mypy_cache", "test-output", ".data"}
# The hand-over note quotes the payer mapping it asked for; it is kept as received.
SKIP_FILES = {Path("docs") / "handover-from-claims-poc.md"}


def text_files() -> list[Path]:
    out = []
    for path in AUT_DIR.rglob("*"):
        rel = path.relative_to(AUT_DIR)
        if path.is_dir() or SKIP_DIRS.intersection(rel.parts) or rel in SKIP_FILES:
            continue
        if path.suffix.lower() in {".exe", ".dll", ".ico", ".png", ".db", ".pyc", ".obj", ".lib", ".pdb"}:
            continue
        out.append(path)
    return out


def test_there_are_files_to_check():
    assert len(text_files()) > 100


@pytest.mark.parametrize("name", ["file contents", "file names"])
def test_no_forbidden_name(name):
    bad = []
    for path in text_files():
        rel = path.relative_to(AUT_DIR).as_posix()
        if name == "file names":
            if PATTERN.search(rel):
                bad.append(rel)
            continue
        text = path.read_bytes().decode("utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            if PATTERN.search(line):
                bad.append(f"{rel}:{i}")
    assert not bad, "forbidden names in: " + ", ".join(bad[:20])
