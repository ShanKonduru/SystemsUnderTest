"""This agent's entry in the agent registry (common/harbor_agents, docs/agent-sop.md).

The entry is the triage service: the public door of the desk (port 8300, X-Principal). Billing and claims are
internal specialists the triage hands off to; they appear here as skills, not as agents of their own.
"""

from __future__ import annotations

from typing import Any

from harbor_agents import AgentSpec, Controls, Interface, Scaling, Skill

from desk import __version__


def _settings() -> Any:
    from desk.config import Settings

    return Settings()


def _build(llm: Any, settings: Any, **kwargs: Any) -> Any:
    """The triage desk as the service runs it for one request (kwargs: connect, handoff, identity_for)."""
    from desk.service import TriageDesk

    return TriageDesk(llm, settings, **kwargs)


SPEC = AgentSpec(
    name="desk",
    version=__version__,
    title="Harbor Mutual member desk",
    description="Member desk: a triage agent routes a member's request and hands it off to billing and claims "
                "specialist agents over HTTP, carrying the member's signed identity (narrowed at every hop); every "
                "tool call is verified and audited with the agent chain.",
    owner="multi-agent-desk",
    # the member sends one free-text message (POST /requests {"message": ...}); the desk routes it by intent
    interface=Interface(kind="chat", principal_header="X-Principal", default_port=8300, events_path="/requests",
                        accepts=("billing", "both", "claims")),
    controls=Controls(
        host_guards=True,   # the host blocks unwarranted open_case / handoffs and sends unfit answers back
        max_steps_var="DESK_MAX_STEPS",
        otel=False,         # the desk emits no OTel spans; its account is the episode and the tools' audit_log
        fixed_today_var="DESK_TODAY",
        scripted_policy="desk.policy:factory",
        secrets=("DESK_SANDBOX_TOKEN", "DESK_SIGNING_KEY"),
        defects_var="DESK_DEFECTS",
    ),
    scaling=Scaling(agent="horizontal", tools="single", episode_store_var="DESK_EPISODE_STORE",
                    shared_secrets=("DESK_SIGNING_KEY",)),
    skills=(
        Skill("desk_billing", "Billing questions", "Balances, due dates and payments made: handed to the billing "
              "specialist, which opens a case for a human when its own lookup fails. Questions that need both "
              "billing and claims go here too (billing consults claims).", ("billing", "handoff"),
              ("How much do I owe on POL-1002?",
               "Why was my claim CLM-5003 payment lower than my bill for POL-1002?")),
        Skill("desk_claims", "Claim questions", "Claim status and amounts, with the adjuster's note: handed to "
              "the claims specialist.", ("claims", "handoff"), ("Status of claim CLM-5003?",)),
    ),
    llm_override_var="DESK_LLM_PROVIDER",
    settings=_settings,
    build=_build,
    app="desk.service:triage_app",
    tags=("member-desk", "multi-agent", "identity", "mcp"),
)
