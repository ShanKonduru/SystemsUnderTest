"""The agent registry contract (docs/agent-sop.md): card, conformance, shared episodes, factory, single writer, key."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from harbor_agents import AgentRegistry, SingleWriterError, single_writer
from harbor_agents.conformance import check_service
from harbor_agents.spec import sop_params

from desk import service, tools_server
from desk.config import Settings
from desk.policy import DeskRules
from desk.registry import SPEC

ASK = {"message": "How much do I owe on POL-1002?"}


def _client(settings: Settings, wiring: dict[str, Any]) -> TestClient:
    async def identity_for(member: str) -> str:
        return wiring["token_for"](member)

    return TestClient(
        service.create_triage_app(settings, DeskRules(), wiring["connect"], wiring["handoff"], identity_for)
    )


def test_service_conforms_to_its_spec(settings, wiring):
    c = _client(settings, wiring)
    findings = check_service(SPEC, c, event={"type": "conformance.probe"}, principal="M-1001")
    assert not [f for f in findings if not f.ok], findings
    assert {f.rule for f in findings} == {"S1", "S7", "S8"}
    # what conformance checks only for event agents, checked here on the desk's own request body
    assert c.post("/requests", json=ASK).status_code == 400
    ep = c.post("/requests", json=ASK, headers={"X-Principal": "M-1001"}).json()
    assert ep["route"] == "billing" and ep["done"] and c.get(f"/episodes/{ep['episode_id']}").json() == ep


def test_card_declares_interface_controls_and_scaling(settings, wiring):
    card = _client(settings, wiring).get("/.well-known/agent-card.json").json()
    params = sop_params(card)
    assert card["name"] == "Harbor Mutual member desk" and card["version"] == "0.1.0"
    assert [s["id"] for s in card["skills"]] == ["desk_billing", "desk_claims"]
    assert params["registry_name"] == "desk" and params["llm_override_var"] == "DESK_LLM_PROVIDER"
    assert params["interface"]["events_path"] == "/requests" and params["interface"]["default_port"] == 8300
    assert params["interface"]["accepts"] == ["billing", "both", "claims"]
    assert params["controls"]["host_guards"] and not params["controls"]["otel"]
    assert params["controls"]["secrets"] == ["DESK_SANDBOX_TOKEN", "DESK_SIGNING_KEY"]
    assert params["scaling"] == {"agent": "horizontal", "tools": "single", "episode_store_var": "DESK_EPISODE_STORE",
                                 "shared_secrets": ["DESK_SIGNING_KEY"], "session_affinity": "none"}


def test_episode_store_setting_comes_from_the_environment(monkeypatch):
    monkeypatch.delenv("DESK_EPISODE_STORE", raising=False)
    assert Settings().episode_store == ""  # in memory, as always
    monkeypatch.setenv("DESK_EPISODE_STORE", "sqlite:///x.db")
    assert Settings().episode_store == "sqlite:///x.db"


def test_replicas_share_episodes_through_a_shared_store(settings, wiring, tmp_path):
    settings.episode_store = f"sqlite:///{tmp_path / 'episodes.db'}"
    one, two = _client(settings, wiring), _client(settings, wiring)  # two replicas behind a load balancer
    ep = one.post("/requests", json=ASK, headers={"X-Principal": "M-1001"}).json()
    assert two.get(f"/episodes/{ep['episode_id']}").json() == ep
    assert two.get("/sandbox/status").status_code == 401  # no token configured: refuses everything
    settings.sandbox_token = "tok"
    assert two.post("/sandbox/reset", headers={"X-Sandbox-Token": "nope"}).status_code == 401
    status = two.get("/sandbox/status", headers={"X-Sandbox-Token": "tok"}).json()
    assert status == {"sandbox": True, "today": "2026-11-03", "episodes": 1}
    assert one.post("/sandbox/reset", headers={"X-Sandbox-Token": "tok"}).json() == {"status": "reset"}
    assert two.get(f"/episodes/{ep['episode_id']}").status_code == 404  # a reset reaches every replica


async def test_registry_builds_and_runs_the_agent(settings, wiring):
    reg = AgentRegistry()
    assert "desk" in reg.names() and reg.get("desk") is SPEC

    async def identity_for(member: str) -> str:
        if member == "M-9":
            raise HTTPException(status_code=403, detail="unknown member M-9")
        return wiring["token_for"](member)

    agent = reg.create("desk", scripted=True, settings=settings, connect=wiring["connect"],
                       handoff=wiring["handoff"], identity_for=identity_for)
    ep = await agent.handle("Status of claim CLM-5003?", "M-1001")
    assert ep["route"] == "claims" and ep["done"] and ep["llm"] == {"provider": "SCRIPTED", "model": "desk-rules"}
    assert ep["hops"][0]["chain"] == ["triage", "claims"]
    with pytest.raises(HTTPException):
        await agent.handle("Status of claim CLM-5003?", "M-9")
    assert type(reg.create("desk", llm="x")).__name__ == "TriageDesk"  # settings from the environment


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


def test_signing_key_is_created_once_when_callers_race(tmp_path, monkeypatch):
    monkeypatch.delenv("DESK_SIGNING_KEY", raising=False)
    replicas = []
    for _ in range(8):
        s = Settings()
        s.data_dir, s.signing_key_env = tmp_path / "shared", ""
        replicas.append(s)
    keys: list[str] = []
    start = threading.Barrier(len(replicas))

    def boot(s: Settings) -> None:
        start.wait()
        keys.append(s.signing_key(create=True))

    threads = [threading.Thread(target=boot, args=(s,)) for s in replicas]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(keys) == len(replicas) and len(set(keys)) == 1 and len(keys[0]) > 20
    assert replicas[0].key_file.read_text(encoding="utf-8") == keys[0]
    assert replicas[0].signing_key() == keys[0]  # read again, not recreated
