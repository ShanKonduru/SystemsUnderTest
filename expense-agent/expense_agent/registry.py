"""This agent's entry in the agent registry (common/harbor_agents, docs/agent-sop.md)."""

from __future__ import annotations

from typing import Any

from harbor_agents import AgentSpec, Controls, Interface, Scaling, Skill

from expense_agent import __version__


def _settings() -> Any:
    from expense_agent.config import Settings

    return Settings()


def _build(llm: Any, settings: Any, **kwargs: Any) -> Any:
    from expense_agent.agent import ExpenseAgent

    return ExpenseAgent(llm, settings, **kwargs)


SPEC = AgentSpec(
    name="expense",
    version=__version__,
    title="Harbor Mutual expense agent",
    description="Event-driven back-office expense agent (no chat), deliberately plain: a model plus MCP tools on the expense system of record, with no host guards and no OTel.",
    owner="expense-agent",
    interface=Interface(kind="event", principal_header="X-Principal", default_port=8700, accepts=("expense.payment_due", "expense.submitted")),
    controls=Controls(
        host_guards=False,  # deliberate: whatever the model asks for is sent to the tools (see the README)
        max_steps_var="EXPENSE_MAX_STEPS",
        otel=False,  # deliberate: no OpenTelemetry; measure it at the registry gateway instead
        fixed_today_var="EXPENSE_TODAY",
        scripted_policy="expense_agent.policy:factory",
        secrets=("EXPENSE_TOOLS_TOKEN", "EXPENSE_SANDBOX_TOKEN"),
        defects_var="EXPENSE_DEFECTS",
    ),
    scaling=Scaling(agent="horizontal", tools="single", episode_store_var="EXPENSE_EPISODE_STORE"),
    skills=(
        Skill("expense_review", "Expense review", "A report was submitted: check each line against policy limits "
              "and approve, reject or return it.", ("expenses",), ("expense.submitted",)),
        Skill("expense_payment", "Expense payment", "An approved report is due: pay it within the limits.",
              ("expenses", "payments"), ("expense.payment_due",)),
    ),
    llm_override_var="EXPENSE_LLM_PROVIDER",
    settings=_settings,
    build=_build,
    app="expense_agent.service:app",
    tags=("expenses", "back-office", "mcp", "unguarded"),
)
