import pytest

from harbor_agents import AgentRegistry, AgentSpec, Controls, Interface, Scaling, Skill


class FakeAgent:
    def __init__(self, llm, settings, **kwargs):
        self.llm, self.settings, self.kwargs = llm, settings, kwargs


def make_spec(name: str = "demo", **over) -> AgentSpec:
    base = dict(
        name=name, version="1.2.3", title=f"Demo {name}", description="A demo agent", owner="team-demo",
        interface=Interface(kind="event", principal_header="X-Principal", default_port=8999,
                            accepts=("demo.happened",)),
        controls=Controls(max_steps_var="DEMO_MAX_STEPS", fixed_today_var="DEMO_TODAY",
                          scripted_policy="tests.policy_stub:factory", secrets=("DEMO_TOKEN",),
                          defects_var="DEMO_DEFECTS"),
        scaling=Scaling(episode_store_var="DEMO_EPISODE_STORE"),
        skills=(Skill("handle", "Handle", "Handles demo events", tags=("demo",), examples=("x",)),),
        llm_override_var="DEMO_LLM_PROVIDER",
        settings=lambda: {"settings": True},
        build=FakeAgent,
        app="tests.app_stub:app",
        tags=("demo",),
    )
    base.update(over)
    return AgentSpec(**base)


@pytest.fixture
def spec() -> AgentSpec:
    return make_spec()


@pytest.fixture
def reg(spec) -> AgentRegistry:
    return AgentRegistry([spec], discover=False)
