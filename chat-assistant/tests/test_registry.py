"""The agent registry contract (docs/agent-sop.md): public card, conformance, discovery, single-writer tool server."""

import json

import pytest
import uvicorn
from fastapi.testclient import TestClient
from harbor_agents import AgentRegistry, SingleWriterError, single_writer
from harbor_agents.conformance import check_service
from harbor_agents.spec import sop_params

from insurance_copilot.config import Settings
from insurance_copilot.core.intents import ALL_INTENTS
from insurance_copilot.mcp_server import http as http_mod
from insurance_copilot.registry import SPEC
from tests.test_web import web  # noqa: F401  (web is a fixture)

TOKEN = "harbor-sandbox-token"


def test_card_is_public_and_built_from_the_spec(web):  # noqa: F811
    client = TestClient(web[0].app)               # no login
    r = client.get("/.well-known/agent-card.json")
    assert r.status_code == 200 and r.json() == SPEC.card()
    card = r.json()
    params = sop_params(card)
    assert card["name"] == "Harbor Mutual chat assistant" and params["registry_name"] == "chat"
    assert params["interface"]["kind"] == "chat" and params["interface"]["events_path"] is None
    assert params["interface"]["accepts"] == list(ALL_INTENTS)
    assert params["scaling"]["session_affinity"] == "websocket" and params["scaling"]["tools"] == "single"
    assert params["controls"]["host_guards"] and not params["controls"]["otel"]
    assert params["controls"]["scripted_policy"] is None
    assert params["llm_override_var"] == "CHAT_LLM_PROVIDER"


def test_card_exposes_no_secret_values(web, monkeypatch):  # noqa: F811
    monkeypatch.setenv("COPILOT_SANDBOX_TOKEN", "s3cret-token-value")
    text = TestClient(web[0].app).get("/.well-known/agent-card.json").text
    assert "s3cret-token-value" not in text and "test-demo-password" not in text
    assert "DEMO_USER_PASSWORD" in json.loads(text)["capabilities"]["extensions"][0]["params"]["controls"]["secrets"]


def test_service_conforms_to_its_spec(web, settings):  # noqa: F811
    settings.sandbox_mode, settings.sandbox_token = True, TOKEN
    findings = check_service(SPEC, TestClient(web[0].app))
    assert not [f for f in findings if not f.ok], findings
    assert {f.rule for f in findings} == {"S1", "S7"}


def test_spec_is_discoverable_and_names_real_settings():
    reg = AgentRegistry()
    assert "chat" in reg.names() and reg.get("chat") is SPEC
    s = SPEC.settings()
    assert isinstance(s, Settings)
    assert SPEC.controls.max_steps_var == "COPILOT_MAX_STEPS" and SPEC.controls.fixed_today_var == "COPILOT_TODAY"
    with pytest.raises(TypeError):  # a chat agent has no handle(event, principal) to build
        reg.create("chat", llm="x")


def test_http_tool_server_is_the_single_writer(monkeypatch, tmp_path):
    db = tmp_path / "h.db"
    held = {}

    def fake_run(app, **kwargs):
        with pytest.raises(SingleWriterError), single_writer(db):
            pass
        held["checked"] = True

    monkeypatch.setattr(uvicorn, "run", fake_run)
    monkeypatch.setenv("COPILOT_DB", str(db))
    http_mod.serve(9403)
    assert held == {"checked": True}
    with single_writer(db):  # released when the server stops
        pass
