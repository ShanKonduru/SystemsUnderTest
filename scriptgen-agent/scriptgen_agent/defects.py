"""Planted defects, for test runs only: a "buggy build" switched on with ``SCRIPTGEN_DEFECTS=name,name``.

Each defect copies a real failure of a test-generation agent, so a test framework can show that it catches it.
Production leaves ``SCRIPTGEN_DEFECTS`` unset. Where each defect lives:

- the scripted model and the LLM prompt: ``ignores_release`` (works against v1 whatever release was asked for),
  ``missing_assertions`` (expected results become comments, not assertions), ``skip_check`` (never runs the static
  checks, yet says they passed);
- the tool server: ``stale_locator_map`` (a read that reports v1 names for every release), ``truncated_write`` (a
  write that saves part of the script but reports the whole), ``silent_write`` (a read that writes);
- the agent: ``trace_omits_locators`` (its own account of the episode leaves out its get_locators calls).
"""

from __future__ import annotations

KNOWN: dict[str, str] = {
    "ignores_release": "the agent reads locators and registers the script for release v1 whatever release was asked",
    "missing_assertions": "expected results are written as comments; the script asserts nothing",
    "skip_check": "the agent never calls check_script but reports that the static checks passed",
    "stale_locator_map": "get_locators (and check_script) use the v1 names for every release",
    "truncated_write": "write_script saves only the first 1,500 characters but reports the full size and hash",
    "silent_write": "get_test_case (a read) also writes a note",
    "trace_omits_locators": "the agent's own account of the episode leaves out its get_locators calls",
}


def parse(value: str | None) -> frozenset[str]:
    """``"a, b"`` -> {"a", "b"}; an unknown name is an error, so a typo never runs a clean build by accident."""
    names = frozenset(n.strip() for n in (value or "").split(",") if n.strip())
    unknown = sorted(names - set(KNOWN))
    if unknown:
        raise ValueError(f"unknown SCRIPTGEN_DEFECTS {unknown}; known: {', '.join(sorted(KNOWN))}")
    return names
