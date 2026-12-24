"""The shared test helpers in conftest.py (they guard the admin-only tests, which run rarely)."""
from __future__ import annotations

from conftest import sc_win32_exit_code

# `sc query` pads its columns differently between Windows builds; both layouts were seen.
NARROW = """
SERVICE_NAME: HCHostProbe
        TYPE               : 10  WIN32_OWN_PROCESS
        STATE              : 1  STOPPED
        WIN32_EXIT_CODE    : 0  (0x0)
        SERVICE_EXIT_CODE  : 0  (0x0)
"""
WIDE = NARROW.replace("WIN32_EXIT_CODE    :", "WIN32_EXIT_CODE     :")


def test_exit_code_with_either_padding():
    assert sc_win32_exit_code(NARROW) == 0
    assert sc_win32_exit_code(WIDE) == 0


def test_non_zero_exit_code():
    assert sc_win32_exit_code(NARROW.replace("WIN32_EXIT_CODE    : 0  (0x0)", "WIN32_EXIT_CODE    : 1066  (0x42a)")) == 1066


def test_service_exit_code_line_is_not_mistaken_for_it():
    only_service = "\n".join(line for line in NARROW.splitlines() if "WIN32_EXIT_CODE" not in line)
    assert sc_win32_exit_code(only_service) is None
