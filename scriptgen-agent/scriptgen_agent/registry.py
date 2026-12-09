"""This agent's entry in the agent registry (common/harbor_agents, docs/agent-sop.md)."""

from __future__ import annotations

from typing import Any

from harbor_agents import AgentSpec, Controls, Interface, Scaling, Skill

from scriptgen_agent import __version__


def _settings() -> Any:
    from scriptgen_agent.config import Settings

    return Settings()


def _build(llm: Any, settings: Any, **kwargs: Any) -> Any:
    from scriptgen_agent.agent import ScriptAgent

    return ScriptAgent(llm, settings, **kwargs)


SPEC = AgentSpec(
    name="scriptgen",
    version=__version__,
    title="Harbor Mutual script agent",
    description="Event-driven test-automation agent (no chat): turns Automation Lab test cases into Python/Playwright, Java/Selenium or VB.NET/Selenium scripts and publishes them, over MCP tools; deliberately plain (no host guards, no OTel).",
    owner="scriptgen-agent",
    interface=Interface(kind="event", principal_header="X-Principal", default_port=8800, accepts=("script.publish_requested", "script.requested")),
    controls=Controls(
        host_guards=False,  # deliberate: whatever the model asks for is sent to the tools (see the README)
        max_steps_var="SCRIPTGEN_MAX_STEPS",
        otel=False,  # deliberate: no OpenTelemetry; measure it at the registry gateway instead
        fixed_today_var="SCRIPTGEN_TODAY",
        scripted_policy="scriptgen_agent.policy:factory",
        secrets=("SCRIPTGEN_TOOLS_TOKEN", "SCRIPTGEN_SANDBOX_TOKEN"),
        defects_var="SCRIPTGEN_DEFECTS",
    ),
    scaling=Scaling(agent="horizontal", tools="single", episode_store_var="SCRIPTGEN_EPISODE_STORE"),
    skills=(
        Skill("generate_script", "Generate script", "Write a test script for a test case, language and UI "
              "release.", ("test-automation",), ("script.requested",)),
        Skill("publish_script", "Publish script", "Publish a checked script to the library.",
              ("test-automation",), ("script.publish_requested",)),
    ),
    llm_override_var="SCRIPTGEN_LLM_PROVIDER",
    settings=_settings,
    build=_build,
    app="scriptgen_agent.service:app",
    tags=("test-automation", "mcp", "unguarded"),
)
