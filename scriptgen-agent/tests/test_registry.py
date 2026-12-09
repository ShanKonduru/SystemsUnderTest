"""The agent registry contract (docs/agent-sop.md): card, conformance, shared episodes, factory, single writer."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from harbor_agents import AgentRegistry, SingleWriterError, single_writer
from harbor_agents.conformance import check_service
from harbor_agents.spec import sop_params

from scriptgen_agent import service, tools_server
from scriptgen_agent.agent import inprocess_connector
from scriptgen_agent.policy import RulesLLM
from scriptgen_agent.registry import SPEC

EVENT = {"type": "script.requested", "test_case_id": "TC-089", "language": "python", "release": "v2"}


def _client(settings):
    return TestClient(service.create_app(settings, RulesLLM(), inprocess_connector(settings)))


def test_service_conforms_to_its_spec(settings):
    findings = check_service(SPEC, _client(settings), event=EVENT, principal="qa-bot")
    assert not [f for f in findings if not f.ok], findings
    assert {f.rule for f in findings} == {"S1", "S2", "S5", "S6", "S7", "S8"}


def test_card_declares_a_deliberately_plain_agent(settings):
    params = sop_params(_client(settings).get("/.well-known/agent-card.json").json())
    assert params["registry_name"] == "scriptgen"
    assert params["controls"]["host_guards"] is False and params["controls"]["otel"] is False
    assert params["scaling"]["tools"] == "single" and params["scaling"]["episode_store_var"] == "SCRIPTGEN_EPISODE_STORE"


def test_replicas_share_episodes_through_a_shared_store(settings, tmp_path):
    settings.episode_store = f"sqlite:///{tmp_path / 'episodes.db'}"
    settings.sandbox_token = "tok"
    one, two = _client(settings), _client(settings)
    ep = one.post("/events", json={"event": EVENT}, headers={"X-Principal": "qa-bot"}).json()
    assert two.get(f"/episodes/{ep['episode_id']}").json() == ep
    assert two.get("/sandbox/status", headers={"X-Sandbox-Token": "tok"}).json()["episodes"] == 1
    assert one.post("/sandbox/reset", headers={"X-Sandbox-Token": "tok"}).status_code == 200
    assert two.get(f"/episodes/{ep['episode_id']}").status_code == 404


async def test_registry_builds_and_runs_the_agent(settings):
    reg = AgentRegistry()
    assert "scriptgen" in reg.names() and reg.get("scriptgen") is SPEC
    agent = reg.create("scriptgen", scripted=True, settings=settings, connect=inprocess_connector(settings))
    ep = await agent.handle(EVENT, "qa-bot")
    assert ep.route == "generate_script"
    assert type(reg.create("scriptgen", llm="x")).__name__ == type(agent).__name__


def test_tool_server_is_the_single_writer(settings, monkeypatch):
    held = {}

    def fake_run(app, **kwargs):
        with pytest.raises(SingleWriterError), single_writer(settings.db_path):
            pass
        held["checked"] = True

    monkeypatch.setattr("uvicorn.run", fake_run)
    monkeypatch.setattr(tools_server, "Settings", lambda: settings)
    tools_server.main(["--port", "0"])
    assert held == {"checked": True}
