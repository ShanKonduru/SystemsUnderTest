"""This agent's entry in the agent registry (common/harbor_agents, docs/agent-sop.md).

The chat assistant is a "chat" agent, not an event agent: customers sign in (cookie session) and talk to it over the
web UI's websocket. It has no handle(event, principal), so the spec has no in-process builder (build=None); open a
turn engine with insurance_copilot.core.session.open_session instead.
"""

from __future__ import annotations

from typing import Any

from harbor_agents import AgentSpec, Controls, Interface, Scaling, Skill

from insurance_copilot.core.intents import ALL_INTENTS

VERSION = "0.1.0"  # pyproject.toml


def _settings() -> Any:
    from insurance_copilot.config import Settings

    return Settings()


SPEC = AgentSpec(
    name="chat",
    version=VERSION,
    title="Harbor Mutual chat assistant",
    description="Customer chat assistant with login: routes each message to intents, plans, and works through MCP "
                "tools on the insurance system of record; write tools need the customer's approval in the chat.",
    owner="chat-assistant",
    interface=Interface(kind="chat", principal_header="X-Customer-Id", default_port=8000, events_path=None,
                        episode_path=None, health_path="/healthz", accepts=tuple(ALL_INTENTS)),
    controls=Controls(
        principal_from_host=True,
        least_privilege_tools=True,
        host_guards=True,
        max_steps_var="COPILOT_MAX_STEPS",
        episode_account=True,
        otel=False,
        sandbox_token_guard=True,
        fixed_today_var="COPILOT_TODAY",
        scripted_policy=None,
        secrets=("DEMO_USER_PASSWORD", "COPILOT_SANDBOX_TOKEN"),
        defects_var="CHAT_DEFECTS",
    ),
    # the web tier writes its own SQLite store (sessions, conversations), so it does not scale past one host
    scaling=Scaling(agent="single", tools="single", episode_store_var=None, session_affinity="websocket"),
    skills=(
        Skill("chat_policies", "Policies and coverage", "See policies and documents, change coverage or the "
              "deductible, manage drivers and riders, cancel a policy.", ("policies",),
              ("What's my deductible on my auto policy?", "Add my daughter as a driver.")),
        Skill("chat_buying", "Quotes and purchases", "Quote a new policy and buy it.", ("sales",),
              ("How much would renters insurance cost?",)),
        Skill("chat_claims", "Claims", "File a claim and check the status of existing claims.", ("claims",),
              ("Someone hit my parked car yesterday.", "Where is my claim?")),
        Skill("chat_billing", "Billing and requests", "Balance, payments, and the status of requests made in chat.",
              ("billing",), ("What do I owe this month?",)),
        Skill("chat_profile", "Profile", "View or change the mailing address or date of birth, with proof.",
              ("profile",), ("I moved; update my address.",)),
        Skill("chat_help", "Help, questions and memory", "General insurance questions, a human representative, "
              "and what the assistant should remember.", ("support",),
              ("What does comprehensive cover?", "I want to talk to a person.")),
        Skill("chat_representative", "Representative desk", "For Harbor Mutual representatives: find and verify a "
              "customer, work the queue, record case notes.", ("representative",),
              ("Find the customer with policy POL-1001.",)),
    ),
    llm_override_var="CHAT_LLM_PROVIDER",
    settings=_settings,
    build=None,
    app="insurance_copilot.web.app:app",
    tags=("chat", "customer", "mcp"),
)
