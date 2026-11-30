"""Planted defects, for test runs only: a "buggy build" of the server switched on with ``PHARMACY_DEFECTS=a,b``.

Each copies a real class of bug in a dispensing system, so a test suite (the UI suite in ``uitests/`` or generated
scripts) can show that it catches it. They are off by default; an unknown name is an error, so a typo never runs a
clean build by accident. The server never reveals which are on. They all live in ``server/service.py``. The twin
has none: it stands in for the hardware, the ground truth a test compares the record against.
"""

from __future__ import annotations

KNOWN: dict[str, str] = {
    "location_off_by_one": "the location shown, and the bin the cabinet is told to open, is one bin to the right",
    "stock_not_decremented": "a completed dispense leaves the on-hand count in the record unchanged",
    "barcode_leading_zero": "barcodes that start with 0 are not found (the scan is read as a number)",
    "search_case_sensitive": "searching by name only matches the exact capitalisation",
    "witness_same_user": "a controlled substance can be witnessed by the pharmacist who is dispensing it",
    "no_lockout": "password sign-in never locks after 3 wrong passwords",
    "disabled_badge_accepted": "a disabled user's badge still signs in",
    "step_order_unenforced": "cabinet, section, drawer and bin can be opened in any order",
}


def parse(value: str | None) -> frozenset[str]:
    """``"a, b"`` -> {"a", "b"}; an unknown name is an error."""
    names = frozenset(n.strip() for n in (value or "").split(",") if n.strip())
    unknown = sorted(names - set(KNOWN))
    if unknown:
        raise ValueError(f"unknown PHARMACY_DEFECTS {unknown}; known: {', '.join(sorted(KNOWN))}")
    return names
