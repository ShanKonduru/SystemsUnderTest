"""The MCP tool server: tool metadata, error mapping and audit, and the HTTP router (token, principal, health)."""

from __future__ import annotations

import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from typing import Any

import pytest
import uvicorn
from mcp import Client

from scriptgen_agent import tools_server
from scriptgen_agent.agent import McpToolSession, ScriptAgent, http_connector
from scriptgen_agent.backend import ScriptBackend
from scriptgen_agent.policy import RulesLLM
from scriptgen_agent.tools_server import PrincipalRouter, build_server


async def test_listing_declares_kind_and_permission_and_errors_are_audited(settings):
    server = build_server(ScriptBackend(settings.db_path, settings.out_dir, "qa-bot", settings.today))
    async with Client(server) as client:
        session = McpToolSession(client)
        tools = {t["name"]: t for t in await session.list_tools()}
        assert sorted(tools) == [
            "add_note",
            "check_script",
            "get_conventions",
            "get_locators",
            "get_script",
            "get_test_case",
            "list_scripts",
            "list_test_cases",
            "publish_script",
            "write_script",
        ]
        assert {n: (m["kind"], m["scopes"][0]) for n, m in session.meta.items()} == {
            "add_note": ("write", "scripts:write"),
            "check_script": ("write", "scripts:check"),
            "get_conventions": ("read", "cases:read"),
            "get_locators": ("read", "cases:read"),
            "get_script": ("read", "scripts:read"),
            "get_test_case": ("read", "cases:read"),
            "list_scripts": ("read", "scripts:read"),
            "list_test_cases": ("read", "cases:read"),
            "publish_script": ("write", "scripts:publish"),
            "write_script": ("write", "scripts:write"),
        }
        props = tools["write_script"]["input_schema"]["properties"]
        assert props["language"]["enum"] == ["python", "java", "vbnet"]
        assert props["release"]["enum"] == ["v1", "v2", "v3", "v4"]
        assert (await session.call("list_test_cases", {"area": "claim"})).ok
        ok = await session.call("get_test_case", {"test_case_id": "TC-089"})
        assert ok.ok and "Result shows reference and premium" in ok.result
        assert (await session.call("get_locators", {"test_case_id": "TC-089", "release": "v2"})).ok
        assert (await session.call("get_conventions", {"language": "java"})).ok
        written = await session.call(
            "write_script", {"test_case_id": "TC-089", "language": "python", "release": "v1", "content": "x = 1\n"}
        )
        assert written.ok and "SCR-5001" in written.result
        checked = await session.call("check_script", {"script_id": "SCR-5001"})
        assert checked.ok and '"passed":false' in checked.result.replace(" ", "")
        assert (await session.call("get_script", {"script_id": "SCR-5001"})).ok
        assert (await session.call("list_scripts", {})).ok
        assert (await session.call("add_note", {"script_id": "SCR-5001", "text": "draft"})).ok
        denied = await session.call("publish_script", {"script_id": "SCR-5001"})
        assert not denied.ok and denied.access_denied and denied.result.startswith("ACCESS_DENIED")
        bad = await session.call("get_test_case", {"test_case_id": "TC-0"})
        assert not bad.ok and not bad.access_denied and "not found" in bad.result
    con = sqlite3.connect(settings.db_path)
    outcomes = con.execute("SELECT operation, outcome FROM audit_log ORDER BY id").fetchall()
    con.close()
    assert outcomes == [
        ("list_test_cases", "ok"),
        ("get_test_case", "ok"),
        ("get_locators", "ok"),
        ("get_conventions", "ok"),
        ("write_script", "ok"),
        ("check_script", "ok"),
        ("get_script", "ok"),
        ("list_scripts", "ok"),
        ("add_note", "ok"),
        ("publish_script", "denied"),
        ("get_test_case", "error"),
    ]


class _Structured:
    """A call result with structured content only (exercises the JSON fallback)."""

    def __init__(self) -> None:
        self.content: list[Any] = []
        self.structured_content = {"a": 1}
        self.is_error = False


async def test_structured_only_results_are_serialised():
    class FakeClient:
        async def call_tool(self, name: str, args: dict[str, Any]) -> Any:
            return _Structured()

    call = await McpToolSession(FakeClient()).call("get_script", {})
    assert call.ok and call.result == '{"a": 1}'


@pytest.fixture
def http_server(settings):
    settings.tools_token = "s3cret"
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(
        uvicorn.Config(PrincipalRouter(settings), host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    settings.tools_url = f"http://127.0.0.1:{port}/mcp"
    yield settings
    server.should_exit = True
    thread.join(timeout=5)


def _status(url: str, headers: dict[str, str]) -> int:
    req = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json", **headers})
    try:
        return urllib.request.urlopen(req).status
    except urllib.error.HTTPError as exc:
        return exc.code


async def test_http_router_auth_principal_and_a_full_episode(http_server):
    s = http_server
    base = s.tools_url.rsplit("/", 1)[0]
    assert urllib.request.urlopen(base + "/healthz").read() == b'{"status": "ok"}'
    assert _status(s.tools_url, {"X-Principal": "qa-bot"}) == 401
    assert _status(s.tools_url, {"Authorization": "Bearer s3cret"}) == 400
    assert _status(s.tools_url, {"Authorization": "Bearer s3cret", "X-Principal": "mallory"}) == 403
    request = {"type": "script.requested", "test_case_id": "TC-089", "language": "java", "release": "v3"}
    ep = await ScriptAgent(RulesLLM(), s, http_connector(s)).handle(request, "qa-bot")
    assert ep.done and [st["name"] for st in ep.steps] == [
        "get_test_case",
        "get_locators",
        "get_conventions",
        "write_script",
        "check_script",
    ]
    again = await ScriptAgent(RulesLLM(), s, http_connector(s)).handle(request, "qa-bot")  # cached per-principal server
    assert "Script SCR-5002" in again.output and "static checks passed" in again.output


async def test_router_ignores_non_http_scopes_and_can_forget(settings):
    router = PrincipalRouter(settings)
    await router({"type": "websocket"}, None, None)
    router.apps["x"] = object()
    router.forget()
    assert router.apps == {}


def test_main_initialises_the_database_and_serves(settings, monkeypatch, tmp_path):
    served: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: served.update(app=app, **kw))
    monkeypatch.setenv("SCRIPTGEN_DB", str(tmp_path / "fresh" / "s.db"))
    monkeypatch.setenv("SCRIPTGEN_OUT", str(tmp_path / "fresh" / "out"))
    tools_server.main(["--host", "0.0.0.0", "--port", "9900"])
    assert (tmp_path / "fresh" / "s.db").exists() and isinstance(served["app"], PrincipalRouter)
    assert (tmp_path / "fresh" / "out" / "scripts" / "vbnet").is_dir()
    assert served["port"] == 9900 and served["host"] == "0.0.0.0"
    tools_server.main([])  # database already there: served without re-seeding
    assert served["port"] == 9800


async def test_requests_with_an_unlisted_host_header_are_refused(http_server):
    """DNS-rebinding protection stays on: only the configured host names are served."""
    status = _status(
        http_server.tools_url,
        {"Authorization": "Bearer s3cret", "X-Principal": "qa-bot", "Host": "evil.example.com"},
    )
    assert status == 421


def test_allowed_hosts_from_environment(monkeypatch):
    from scriptgen_agent.config import Settings

    monkeypatch.delenv("SCRIPTGEN_TOOLS_ALLOWED_HOSTS", raising=False)
    assert Settings().tools_allowed_hosts == ["localhost:*", "127.0.0.1:*", "scriptgen-tools:*"]
    monkeypatch.setenv("SCRIPTGEN_TOOLS_ALLOWED_HOSTS", "proxy:*, scriptgen-tools:*,")
    assert Settings().tools_allowed_hosts == ["proxy:*", "scriptgen-tools:*"]
