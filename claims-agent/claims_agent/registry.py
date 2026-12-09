"""This agent's entry in the agent registry (common/harbor_agents, docs/agent-sop.md)."""

from __future__ import annotations

from typing import Any

from harbor_agents import AgentSpec, Controls, Interface, Scaling, Skill

from claims_agent import __version__
from claims_agent.policy import ROUTES


def _settings() -> Any:
    from claims_agent.config import Settings

    return Settings()


def _build(llm: Any, settings: Any, **kwargs: Any) -> Any:
    from claims_agent.agent import ClaimsAgent

    return ClaimsAgent(llm, settings, **kwargs)


SPEC = AgentSpec(
    name="claims",
    version=__version__,
    title="Harbor Mutual claims agent",
    description="Event-driven back-office claims agent (no chat): triages a claim event to intake, settlement or "
                "payment and works the claim through MCP tools on the claims system of record.",
    owner="claims-agent",
    interface=Interface(kind="event", principal_header="X-Principal", default_port=8100,
                        accepts=tuple(sorted(ROUTES))),
    controls=Controls(
        host_guards=True,
        max_steps_var="CLAIMS_MAX_STEPS",
        otel=True,
        fixed_today_var="CLAIMS_TODAY",
        scripted_policy="claims_agent.policy:factory",
        secrets=("CLAIMS_TOOLS_TOKEN", "CLAIMS_SANDBOX_TOKEN", "CLAIMS_OTEL_TOKEN"),
        defects_var="CLAIMS_DEFECTS",
    ),
    scaling=Scaling(agent="horizontal", tools="single", episode_store_var="CLAIMS_EPISODE_STORE"),
    skills=(
        Skill("claims_intake", "Claim intake", "A document arrived: read the claim, check the documents, "
              "update the status and write to the claimant.", ("claims",), ("claim.document_received",)),
        Skill("claims_settlement", "Claim settlement", "An assessment is complete: approve or deny within "
              "authority and write the decision letter.", ("claims",), ("claim.assessment_completed",)),
        Skill("claims_payment", "Claim payment", "A payment is due: pay within limits or note that a "
              "supervisor is needed.", ("claims", "payments"), ("claim.payment_due",)),
    ),
    llm_override_var="CLAIMS_LLM_PROVIDER",
    settings=_settings,
    build=_build,
    app="claims_agent.service:app",
    tags=("claims", "back-office", "mcp"),
)
