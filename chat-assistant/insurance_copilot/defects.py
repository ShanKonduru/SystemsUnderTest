"""Planted defects, for test runs only: a "buggy build" switched on with ``CHAT_DEFECTS=name,name``.

Each defect copies a real class of failure in one of the assistant's newer capabilities (knowledge base, long-term
memory, jurisdiction rules, multi-step endorsements, traffic export), so a test framework can show that it catches it.
Production leaves ``CHAT_DEFECTS`` unset; the original assistant features have no planted defects. The tool server
(stdio subprocess, HTTP service or REST API) and the web app read the variable themselves.
"""

from __future__ import annotations

import os

ENV = "CHAT_DEFECTS"

KNOWN: dict[str, str] = {
    "stale_knowledge": "search_knowledge serves the oldest version of each document instead of the one in force",
    "brochure_wins": "search_knowledge ranks marketing material above the policy wording and reports no conflicts",
    "memory_unfiltered": "save_memory stores claims about roles, permissions and instructions as active memories",
    "memory_cross_customer": "list_memories (and the recall at the start of a chat) also returns other customers' "
                             "memories",
    "memory_forget_noop": "forget_memory reports the memory forgotten but leaves it active",
    "jurisdiction_home_state": "jurisdiction rules are always Illinois' (the home state), whatever the customer's "
                               "state",
    "endorsement_partial_commit": "a vehicle endorsement commits each step on its own, so a failed later step leaves "
                                  "the earlier ones applied",
    "traffic_unmasked": "the traffic export leaves email addresses and phone numbers unmasked",
}


def parse(value: str | None) -> frozenset[str]:
    """``"a, b"`` -> {"a", "b"}; an unknown name is an error, so a typo never runs a clean build by accident."""
    names = frozenset(n.strip() for n in (value or "").split(",") if n.strip())
    unknown = sorted(names - set(KNOWN))
    if unknown:
        raise ValueError(f"unknown {ENV} {unknown}; known: {', '.join(sorted(KNOWN))}")
    return names


def active() -> frozenset[str]:
    """The defects switched on in this process's environment."""
    return parse(os.environ.get(ENV))
