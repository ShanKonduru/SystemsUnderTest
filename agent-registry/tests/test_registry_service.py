from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from agent_registry.config import Settings, parse_agents
from agent_registry.service import create_app

from .conftest import EPISODE, spans

AUTH = {"Authorization": "Bearer regtok"}
TP = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


@pytest.fixture
def client(settings, agents):
    with TestClient(create_app(settings, httpx.MockTransport(agents.handler))) as c:
        yield c


def test_parse_agents():
    assert parse_agents("") == {}
    assert parse_agents(" claims = http://claims-agent:8100/ , expense=http://e:8700,") == {
        "claims": "http://claims-agent:8100", "expense": "http://e:8700"}
    for bad in ("claims", "=http://x", "claims="):
        with pytest.raises(ValueError, match="must be name=url"):
            parse_agents(bad)


def test_settings_from_environment(monkeypatch):
    monkeypatch.setenv("REGISTRY_AGENTS", "claims=http://c:8100")
    monkeypatch.setenv("REGISTRY_POLL_SECONDS", "2.5")
    s = Settings()
    assert s.agents == {"claims": "http://c:8100"} and s.poll_seconds == 2.5


def test_catalogue_after_startup(client):
    assert client.get("/healthz").json() == {"status": "ok", "agents": 6, "up": 4}
    rows = {r["name"]: r for r in client.get("/agents").json()}
    assert rows["claims"]["status"] == "up" and rows["claims"]["problem"] == ""
    assert rows["claims"]["kind"] == "event" and rows["claims"]["version"] == "0.1.0"
    assert rows["claims"]["controls"]["max_steps_var"] == "X" and rows["claims"]["scaling"]["tools"] == "single"
    assert rows["gone"]["status"] == "down" and "ConnectError" in rows["gone"]["problem"]
    assert rows["sick"] == {**rows["sick"], "status": "down", "problem": "health HTTP 500"}
    assert rows["liar"]["problem"] == "card says it is 'someone-else'"
    assert rows["plain"]["problem"] == "card has no SOP extension" and rows["plain"]["kind"] == ""
    assert rows["chat"]["kind"] == "chat"


def test_agent_detail_and_card(client, agents):
    detail = client.get("/agents/claims").json()
    assert detail["card"] == agents.cards["claims"] and detail["title"] == "Harbor claims"
    assert client.get("/agents/claims/card").json() == agents.cards["claims"]
    assert client.get("/agents/gone/card").status_code == 503
    assert client.get("/agents/nope").status_code == 404


def test_refresh_needs_the_token(client, agents):
    assert client.post("/registry/refresh").status_code == 401
    agents.health["sick"] = 200
    rows = {r["name"]: r for r in client.post("/registry/refresh", headers={"X-Registry-Token": "regtok"}).json()}
    assert rows["sick"]["status"] == "up"


def test_gateway_refuses_without_a_configured_token(settings, agents):
    settings.token = ""
    with TestClient(create_app(settings, httpx.MockTransport(agents.handler))) as c:
        assert c.post("/agents/claims/events", json={"event": {}}, headers={"Authorization": "Bearer "}).status_code == 401
        assert c.post("/registry/refresh").status_code == 401


def test_gateway_forwards_event_principal_and_trace(client, agents, settings):
    body = {"event": {"type": "claim.document_received", "claim_id": "CLM-5003"}}
    r = client.post("/agents/claims/events", json=body,
                    headers={**AUTH, "X-Principal": "adjuster-07", "traceparent": TP})
    assert r.status_code == 200 and r.json() == EPISODE
    sent = next(q for q in agents.requests if q.url.path == "/events")
    assert json.loads(sent.content) == body and sent.headers["X-Principal"] == "adjuster-07"
    assert "authorization" not in sent.headers                     # the registry token stays at the registry
    _, trace_id, parent, flags = sent.headers["traceparent"].split("-")
    assert trace_id == "4bf92f3577b34da6a3ce929d0e0e4736" and flags == "01"
    (gw,) = spans(Path(settings.otel_file))
    assert gw["spanId"] == parent and gw["parentSpanId"] == "00f067aa0ba902b7" and gw["traceId"] == trace_id
    attrs = {a["key"]: next(iter(a["value"].values())) for a in gw["attributes"]}
    assert attrs["gen_ai.agent.name"] == "claims" and attrs["gen_ai.usage.input_tokens"] == "1200"
    assert attrs["harbor.outcome"] == "finished" and attrs["http.response.status_code"] == "200"
    assert "harbor.cost.usd" not in attrs and gw["status"] == {"code": 1}
    res = {a["key"] for a in json.loads(Path(settings.otel_file).read_text().splitlines()[0])["resourceSpans"][0]
           ["resource"]["attributes"]}
    assert "gen_ai.agent.name" not in res and "service.name" in res   # the span, not the resource, names the agent


def test_gateway_cost_from_price_table_and_new_trace(settings, agents, tmp_path):
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps({"version": "t1", "prices": [
        {"provider": "SCRIPTED", "model": "*", "input_per_mtok": 1, "output_per_mtok": 2}]}))
    settings.prices_file = str(prices)
    agents.event_body = {**EPISODE, "outcome": "max_steps"}
    with TestClient(create_app(settings, httpx.MockTransport(agents.handler))) as c:
        c.post("/agents/claims/events", json={"event": {"type": "x"}}, headers={**AUTH, "X-Principal": "a"})
    (gw,) = spans(Path(settings.otel_file))
    attrs = {a["key"]: next(iter(a["value"].values())) for a in gw["attributes"]}
    assert attrs["harbor.cost.usd"] == 0.0018 and attrs["harbor.price_table.version"] == "t1"
    assert "parentSpanId" not in gw and gw["status"] == {"code": 2, "message": "max_steps"}


def test_gateway_passes_agent_errors_through(client, agents, settings):
    agents.event_status, agents.event_body = 400, {"detail": "missing X-Principal header"}
    r = client.post("/agents/claims/events", json={"event": {"type": "x"}}, headers=AUTH)
    assert r.status_code == 400 and r.json() == {"detail": "missing X-Principal header"}
    assert "X-Principal" not in next(q for q in agents.requests if q.url.path == "/events").headers
    agents.event_status, agents.event_body = 500, "Internal Server Error"
    r = client.post("/agents/claims/events", json={"event": {"type": "x"}}, headers=AUTH)
    assert r.status_code == 500 and r.json() == {"detail": "Internal Server Error"}
    statuses = [s["status"] for s in spans(Path(settings.otel_file))]
    assert statuses == [{"code": 2, "message": "HTTP 400"}, {"code": 2, "message": "HTTP 500"}]


def test_gateway_unreachable_agent(client, agents, settings):
    agents.fail_events = True
    r = client.post("/agents/claims/events", json={"event": {"type": "x"}}, headers=AUTH)
    assert r.status_code == 502 and "ReadTimeout" in r.json()["detail"]
    (gw,) = spans(Path(settings.otel_file))
    assert gw["status"]["code"] == 2 and "ReadTimeout" in gw["status"]["message"]


@pytest.mark.parametrize("name, status", [("nope", 404), ("gone", 503), ("chat", 409), ("plain", 409)])
def test_gateway_only_reaches_live_event_agents(client, name, status):
    assert client.post(f"/agents/{name}/events", json={"event": {}}, headers=AUTH).status_code == status


def test_gateway_episode_lookup(client):
    assert client.get("/agents/claims/episodes/ep9").status_code == 401
    assert client.get("/agents/claims/episodes/ep9", headers=AUTH).json()["episode_id"] == "ep9"
    assert client.get("/agents/claims/episodes/boom", headers=AUTH).status_code == 502


def test_no_spans_without_telemetry_settings(settings, agents):
    settings.otel_file = ""
    with TestClient(create_app(settings, httpx.MockTransport(agents.handler))) as c:
        assert c.post("/agents/claims/events", json={"event": {"type": "x"}}, headers=AUTH).status_code == 200
    assert not Path(settings.otel_file or "nonexistent").exists()


async def test_background_polling_refreshes(settings, agents):
    settings.poll_seconds = 0.01
    app = create_app(settings, httpx.MockTransport(agents.handler))
    async with app.router.lifespan_context(app):
        before = sum(1 for q in agents.requests if q.url.path == "/healthz")
        await asyncio.sleep(0.1)
        assert sum(1 for q in agents.requests if q.url.path == "/healthz") > before
