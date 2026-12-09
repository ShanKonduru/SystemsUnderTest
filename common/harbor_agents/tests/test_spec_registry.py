import importlib
import os
from types import SimpleNamespace

import pytest

from harbor_agents import ENTRY_POINT_GROUP, AgentRegistry, UnknownAgentError
from harbor_agents.spec import SOP_EXTENSION_URI, sop_params

from .conftest import FakeAgent, make_spec


def test_card_has_a2a_fields_and_sop_extension(spec):
    card = spec.card()
    assert card["name"] == "Demo demo" and card["version"] == "1.2.3"
    assert card["defaultInputModes"] == ["application/json"]
    assert card["skills"][0] == {"id": "handle", "name": "Handle", "description": "Handles demo events",
                                 "tags": ["demo"], "examples": ["x"]}
    params = sop_params(card)
    assert params["registry_name"] == "demo"
    assert params["interface"]["principal_header"] == "X-Principal"
    assert "url" not in params["interface"]
    assert params["controls"]["max_steps_var"] == "DEMO_MAX_STEPS"
    assert params["scaling"] == {"agent": "horizontal", "tools": "single", "episode_store_var": "DEMO_EPISODE_STORE",
                                 "shared_secrets": [], "session_affinity": "none"}


def test_card_url_and_extension_uri(spec):
    card = spec.card(base_url="http://claims-agent:8100/")
    assert sop_params(card)["interface"]["url"] == "http://claims-agent:8100"
    assert card["capabilities"]["extensions"][0]["uri"] == SOP_EXTENSION_URI


@pytest.mark.parametrize("card", [{}, {"capabilities": {"extensions": [{"uri": "other"}]}},
                                  {"capabilities": {"extensions": [{"uri": SOP_EXTENSION_URI, "params": 3}]}},
                                  {"capabilities": {"extensions": ["junk"]}}])
def test_sop_params_absent(card):
    assert sop_params(card) is None


def test_register_get_names_cards(reg, spec):
    assert reg.names() == ["demo"] and reg.get("demo") is spec and reg.specs() == [spec]
    assert reg.register(spec) is spec  # same object again is fine
    with pytest.raises(ValueError, match="already registered"):
        reg.register(make_spec())
    reg.register(make_spec(version="2"), replace=True)
    assert reg.get("demo").version == "2"
    cards = reg.cards({"demo": "http://x"})
    assert sop_params(cards["demo"])["interface"]["url"] == "http://x"


def test_unknown_agent(reg):
    with pytest.raises(UnknownAgentError, match="no agent 'nope'; known: demo"):
        reg.get("nope")
    with pytest.raises(UnknownAgentError, match="known: none"):
        AgentRegistry(discover=False).get("x")


def test_discover_from_entry_points(monkeypatch):
    good, other = make_spec("alpha"), make_spec("beta")

    def broken():
        raise ImportError("app not installed")

    eps = [SimpleNamespace(load=lambda: good), SimpleNamespace(load=broken),
           SimpleNamespace(load=lambda: "not a spec"), SimpleNamespace(load=lambda: other)]
    seen = {}

    def fake_entry_points(group):
        seen["group"] = group
        return eps

    monkeypatch.setattr(importlib.import_module("harbor_agents.registry"), "entry_points", fake_entry_points)
    reg = AgentRegistry()
    assert reg.names() == ["alpha", "beta"]
    assert seen["group"] == ENTRY_POINT_GROUP
    assert reg.discover() == ["alpha", "beta"]


def test_create_with_given_llm_and_settings(reg):
    agent = reg.create("demo", llm="LLM", settings="S", connect="C")
    assert isinstance(agent, FakeAgent)
    assert (agent.llm, agent.settings, agent.kwargs) == ("LLM", "S", {"connect": "C"})


def test_create_settings_from_spec(reg):
    assert reg.create("demo", llm="LLM").settings == {"settings": True}
    reg.register(make_spec("bare", settings=None), replace=True)
    assert reg.create("bare", llm="LLM").settings is None


def test_create_scripted_builds_offline_model(reg):
    agent = reg.create("demo", scripted=True)
    assert type(agent.llm).__name__ == "_Policy"     # the scripted policy is the model


def test_create_default_uses_override_var(reg, monkeypatch):
    monkeypatch.setenv("DEMO_LLM_PROVIDER", "SCRIPTED")
    monkeypatch.setenv("LLM_SCRIPT", "tests.policy_stub:factory")
    agent = reg.create("demo")
    assert type(agent.llm).__name__ == "_Policy"     # the scripted policy is the model
    assert os.environ["DEMO_LLM_PROVIDER"] == "SCRIPTED"


def test_create_errors():
    reg = AgentRegistry([make_spec("nobuild", build=None),
                         make_spec("nopolicy", controls=make_spec().controls.__class__())], discover=False)
    with pytest.raises(TypeError, match="no in-process builder"):
        reg.create("nobuild", llm="x")
    with pytest.raises(ValueError, match="no scripted policy"):
        reg.create("nopolicy", scripted=True)


def test_discover_from_env_and_known_modules(monkeypatch):
    reg_mod = importlib.import_module("harbor_agents.registry")
    monkeypatch.setattr(reg_mod, "entry_points", lambda group: [])
    monkeypatch.setattr(reg_mod, "KNOWN_SPECS", ("tests.spec_stub:OTHER", "no_such_app.registry:SPEC"))
    monkeypatch.setenv("HARBOR_AGENT_SPECS", "tests.spec_stub, tests.spec_stub:SPEC ,")
    reg = AgentRegistry()
    assert reg.discover() == ["fromenv", "other"]          # "tests.spec_stub" means tests.spec_stub:SPEC
    assert reg.names() == ["fromenv", "other"]
