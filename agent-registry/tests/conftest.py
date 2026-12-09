from __future__ import annotations

import json

import httpx
import pytest
from harbor_agents import AgentSpec, Controls, Interface, Scaling

from agent_registry.config import Settings


def spec(name: str, kind: str = "event", header: str = "X-Principal") -> AgentSpec:
    return AgentSpec(
        name=name, version="0.1.0", title=f"Harbor {name}", description="d", owner=name,
        interface=Interface(kind=kind, principal_header=header, default_port=8100,
                            events_path="/events" if kind == "event" else None,
                            episode_path="/episodes/{id}" if kind == "event" else None),
        controls=Controls(max_steps_var="X"), scaling=Scaling(),
    )


EPISODE = {"episode_id": "ep1", "principal": "adjuster-07", "route": "claims_intake", "outcome": "finished",
           "done": True, "steps": [{}, {}, {}], "held": [], "llm": {"provider": "SCRIPTED", "model": "rules"},
           "usage": {"input_tokens": 1200, "output_tokens": 300}}


class FakeAgents:
    """Stands in for the running agents: routes by host name."""

    def __init__(self) -> None:
        self.cards = {"claims": spec("claims").card(), "chat": spec("chat", "chat", "X-Customer-Id").card(),
                      "liar": spec("someone-else").card(), "plain": {"name": "no extension"}}
        self.health = {"claims": 200, "chat": 200, "liar": 200, "plain": 200, "sick": 500}
        self.requests: list[httpx.Request] = []
        self.event_status = 200
        self.event_body: object = EPISODE
        self.fail_events = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if host == "gone":
            raise httpx.ConnectError("connection refused", request=request)
        if path == "/.well-known/agent-card.json":
            return httpx.Response(200, json=self.cards.get(host, spec(host).card()))
        if path == "/healthz":
            return httpx.Response(self.health.get(host, 200), json={"status": "ok"})
        if path == "/events":
            if self.fail_events:
                raise httpx.ReadTimeout("slow", request=request)
            if isinstance(self.event_body, str):
                return httpx.Response(self.event_status, text=self.event_body)
            return httpx.Response(self.event_status, json=self.event_body)
        if path.startswith("/episodes/"):
            if path.endswith("/boom"):
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(200, json={**EPISODE, "episode_id": path.rsplit("/", 1)[1]})
        return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture
def agents() -> FakeAgents:
    return FakeAgents()


@pytest.fixture
def settings(tmp_path) -> Settings:
    s = Settings()
    s.agents = {name: f"http://{name}:8000" for name in ("claims", "chat", "gone", "sick", "liar", "plain")}
    s.token, s.poll_seconds, s.probe_timeout = "regtok", 3600, 1
    s.prices_file = ""
    s.otel_file = str(tmp_path / "otel" / "spans.jsonl")
    s.otel_endpoint = s.otel_token = s.environment = ""
    return s


def spans(path) -> list[dict]:
    out = []
    for line in path.read_text().splitlines():
        out += json.loads(line)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    return out
