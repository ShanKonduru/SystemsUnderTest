"""The agent registry contract (docs/agent-sop.md): card, conformance, shared episodes, trace context, factory."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from harbor_agents import AgentRegistry, SingleWriterError, single_writer
from harbor_agents.conformance import check_service
from harbor_agents.spec import sop_params

from claims_agent import service, tools_server
from claims_agent.agent import inprocess_connector
from claims_agent.policy import RulesLLM
from claims_agent.registry import SPEC

EVENT = {"type": "claim.document_received", "claim_id": "CLM-5003", "document_id": "DOC-77"}
TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


def _client(settings, **kw):
    return TestClient(service.create_app(settings, RulesLLM(), inprocess_connector(settings), **kw))


def test_service_conforms_to_its_spec(settings):
    findings = check_service(SPEC, _client(settings), event=EVENT, principal="adjuster-07")
    assert not [f for f in findings if not f.ok], findings
    assert {f.rule for f in findings} == {"S1", "S2", "S5", "S6", "S7", "S8"}


def test_card_declares_interface_controls_and_scaling(settings):
    card = _client(settings).get("/.well-known/agent-card.json").json()
    params = sop_params(card)
    assert card["name"] == "Harbor Mutual claims agent" and card["version"] == "0.1.0"
    assert [s["id"] for s in card["skills"]] == ["claims_intake", "claims_settlement", "claims_payment"]
    assert params["interface"]["accepts"] == ["claim.assessment_completed", "claim.document_received",
                                              "claim.payment_due"]
    assert params["controls"]["host_guards"] and params["controls"]["otel"]
    assert params["scaling"] == {"agent": "horizontal", "tools": "single", "episode_store_var": "CLAIMS_EPISODE_STORE",
                                 "shared_secrets": [], "session_affinity": "none"}


def test_replicas_share_episodes_through_a_shared_store(settings, tmp_path):
    settings.episode_store = f"sqlite:///{tmp_path / 'episodes.db'}"
    one, two = _client(settings), _client(settings)          # two replicas behind a load balancer
    ep = one.post("/events", json={"event": EVENT}, headers={"X-Principal": "adjuster-07"}).json()
    assert two.get(f"/episodes/{ep['episode_id']}").json() == ep
    settings.sandbox_token = "tok"
    assert two.get("/sandbox/status", headers={"X-Sandbox-Token": "tok"}).json()["episodes"] == 1
    assert one.post("/sandbox/reset", headers={"X-Sandbox-Token": "tok"}).json() == {"status": "reset"}
    assert two.get(f"/episodes/{ep['episode_id']}").status_code == 404     # a reset reaches every replica


def test_episode_spans_join_the_callers_trace_and_carry_tokens(settings, tmp_path):
    settings.otel_file = str(tmp_path / "spans.jsonl")
    c = _client(settings)
    c.post("/events", json={"event": EVENT}, headers={"X-Principal": "adjuster-07", "traceparent": TRACEPARENT})
    c.post("/events", json={"event": EVENT}, headers={"X-Principal": "adjuster-07", "traceparent": "junk"})
    first, second = (json.loads(line)["resourceSpans"][0]["scopeSpans"][0]["spans"]
                     for line in (tmp_path / "spans.jsonl").read_text().splitlines())
    root = first[0]
    assert root["traceId"] == "4bf92f3577b34da6a3ce929d0e0e4736" and root["parentSpanId"] == "00f067aa0ba902b7"
    assert all(s["traceId"] == root["traceId"] for s in first)
    attrs = {a["key"]: next(iter(a["value"].values())) for a in root["attributes"]}
    assert attrs["gen_ai.provider.name"] == "SCRIPTED" and attrs["gen_ai.request.model"] == "claims-rules"
    assert int(attrs["gen_ai.usage.input_tokens"]) >= 0 and "gen_ai.usage.output_tokens" in attrs
    assert second[0]["traceId"] != root["traceId"] and "parentSpanId" not in second[0]   # bad header: own trace


async def test_registry_builds_and_runs_the_agent(settings):
    reg = AgentRegistry()
    assert "claims" in reg.names() and reg.get("claims") is SPEC
    agent = reg.create("claims", scripted=True, settings=settings, connect=inprocess_connector(settings))
    ep = await agent.handle(EVENT, "adjuster-07")
    assert ep.route == "claims_intake" and ep.done
    assert type(reg.create("claims", llm="x")).__name__ == "ClaimsAgent"      # settings from the environment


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
