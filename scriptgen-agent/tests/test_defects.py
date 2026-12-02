"""The planted-defect switch: names, parsing, and that a clean build has none."""

from __future__ import annotations

import pytest

from scriptgen_agent.config import Settings
from scriptgen_agent.defects import KNOWN, parse


def test_parse_names_and_reject_typos():
    assert parse(None) == frozenset() and parse(" ") == frozenset()
    assert parse("skip_check, truncated_write,") == {"skip_check", "truncated_write"}
    with pytest.raises(ValueError, match=r"unknown SCRIPTGEN_DEFECTS \['skip_checks'\]"):
        parse("skip_checks")


def test_the_defect_list_is_the_contract():
    assert sorted(KNOWN) == [
        "ignores_release",
        "missing_assertions",
        "silent_write",
        "skip_check",
        "stale_locator_map",
        "trace_omits_locators",
        "truncated_write",
    ]


def test_settings_read_the_defects_and_default_to_none(monkeypatch):
    monkeypatch.delenv("SCRIPTGEN_DEFECTS", raising=False)
    assert Settings().defects == frozenset()
    monkeypatch.setenv("SCRIPTGEN_DEFECTS", "silent_write")
    assert Settings().defects == {"silent_write"}
