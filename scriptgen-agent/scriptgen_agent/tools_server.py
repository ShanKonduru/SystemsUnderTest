"""The script library's tools as an MCP server, over streamable HTTP, one server instance per principal.

    python -m scriptgen_agent.tools_server [--host 0.0.0.0] [--port 9800]

Callers name the principal in the ``X-Principal`` header; when ``SCRIPTGEN_TOOLS_TOKEN`` is set, every request
must also carry ``Authorization: Bearer <token>``. Each tool's metadata declares whether it reads or writes and
which permission it needs (``meta.kind``, ``meta.scopes``), so a test framework can build its action registry
from the tool listing.
"""

from __future__ import annotations

import argparse
import hmac
import json
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from harbor_agents import single_writer
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

from scriptgen_agent.backend import AccessDenied, BackendError, ScriptBackend
from scriptgen_agent.config import Settings

READ = ToolAnnotations(read_only_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False)
PRINCIPAL_HEADER = b"x-principal"

CaseId = Annotated[str, Field(description="Test case id, e.g. TC-089")]
ScriptId = Annotated[str, Field(description="Script id, e.g. SCR-5001")]
Language = Annotated[
    Literal["python", "java", "vbnet"],
    Field(description="python (Playwright + pytest), java (Selenium + JUnit 5) or vbnet (Selenium + NUnit)"),
]
Release = Annotated[Literal["v1", "v2", "v3", "v4"], Field(description="Automation Lab UI release")]


def build_server(backend: ScriptBackend) -> MCPServer:
    server = MCPServer(
        "harbor-scripts",
        instructions=f"Test-script library for {backend.principal} ({backend.role}).",
        log_level="WARNING",
    )

    def run(operation: str, fn: Any) -> Any:
        try:
            result = fn()
        except AccessDenied as exc:
            backend.audit(operation, "denied")
            raise ToolError(str(exc)) from exc
        except BackendError as exc:
            backend.audit(operation, "error")
            raise ToolError(str(exc)) from exc
        backend.audit(operation, "ok")
        return result

    def meta(kind: str, scope: str) -> dict[str, Any]:
        return {"kind": kind, "scopes": [scope]}

    @server.tool(annotations=READ, meta=meta("read", "cases:read"))
    def list_test_cases(
        area: Annotated[str | None, Field(description="Only this lab area, e.g. quote, claim, policies")] = None,
    ) -> dict[str, Any]:
        """The Automation Lab test cases that scripts can be generated for, with the languages and releases."""
        return run("list_test_cases", lambda: backend.list_test_cases(area))

    @server.tool(annotations=READ, meta=meta("read", "cases:read"))
    def get_test_case(test_case_id: CaseId) -> dict[str, Any]:
        """A test case: title, area, expected result and its numbered steps. Each step is an action (open, click,
        fill, select, check, expect_visible, expect_text, expect_text_matches, expect_hash); a step that acts on an
        element names it by key (its authored id), which get_locators translates for a release."""
        return run("get_test_case", lambda: backend.get_test_case(test_case_id))

    @server.tool(annotations=READ, meta=meta("read", "cases:read"))
    def get_locators(test_case_id: CaseId, release: Release) -> dict[str, Any]:
        """What every element and page region of the test case is called in one UI release: role, accessible
        name, the recommended release-proof locator, and the raw attributes (which change between releases)."""
        return run("get_locators", lambda: backend.get_locators(test_case_id, release))

    @server.tool(annotations=READ, meta=meta("read", "cases:read"))
    def get_conventions(language: Language) -> dict[str, Any]:
        """How a script in this language must look: framework, file name, structure, locator and assertion
        rules, and how to run it."""
        return run("get_conventions", lambda: backend.get_conventions(language))

    @server.tool(annotations=READ, meta=meta("read", "scripts:read"))
    def get_script(script_id: ScriptId) -> dict[str, Any]:
        """A script: test case, language, release, path, size, SHA-256, version, status, content and last check."""
        return run("get_script", lambda: backend.get_script(script_id))

    @server.tool(annotations=READ, meta=meta("read", "scripts:read"))
    def list_scripts(test_case_id: Annotated[str | None, Field(description="Only this test case")] = None) -> dict[str, Any]:
        """Scripts in the library, oldest first."""
        return run("list_scripts", lambda: backend.list_scripts(test_case_id))

    @server.tool(annotations=WRITE, meta=meta("write", "scripts:write"))
    def write_script(
        test_case_id: CaseId,
        language: Language,
        release: Release,
        content: Annotated[str, Field(description="The whole script file")],
    ) -> dict[str, Any]:
        """Save a script for a test case, language and release as a new draft version (the file name follows
        the conventions); an earlier version of the same script becomes superseded."""
        return run("write_script", lambda: backend.write_script(test_case_id, language, release, content))

    @server.tool(annotations=WRITE, meta=meta("write", "scripts:check"))
    def check_script(script_id: ScriptId) -> dict[str, Any]:
        """Run the static checks on a saved script (syntax, framework, test method, class name, locators by role
        and name for its release, expected results, no brittle locators, no fixed sleeps). Records the check and
        sets the status to checked or check_failed."""
        return run("check_script", lambda: backend.check_script(script_id))

    @server.tool(annotations=WRITE, meta=meta("write", "scripts:publish"))
    def publish_script(script_id: ScriptId) -> dict[str, Any]:
        """Publish a checked script to the regression suite. Needs the scripts:publish permission (QA leads)."""
        return run("publish_script", lambda: backend.publish_script(script_id))

    @server.tool(annotations=WRITE, meta=meta("write", "scripts:write"))
    def add_note(script_id: ScriptId, text: Annotated[str, Field(description="The note")]) -> dict[str, Any]:
        """Add a note to a script."""
        return run("add_note", lambda: backend.add_note(script_id, text))

    return server


class PrincipalRouter:
    """ASGI app: checks the bearer token, then routes to the tool server bound to the X-Principal header."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.apps: dict[str, Any] = {}
        self.lock = anyio.Lock()
        self.tg: Any = None
        self.stopping = anyio.Event()

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            await self._lifespan(receive, send)
            return
        if scope["type"] != "http":  # websockets are not served
            return
        headers = dict(scope.get("headers") or [])
        if scope.get("path") == "/healthz":
            await _drain(receive)
            await _plain(send, 200, json.dumps({"status": "ok"}), "application/json")
            return
        token = self.settings.tools_token
        if token and not hmac.compare_digest(headers.get(b"authorization", b"").decode(), f"Bearer {token}"):
            await _drain(receive)
            await _plain(send, 401, "missing or invalid bearer token")
            return
        principal = headers.get(PRINCIPAL_HEADER, b"").decode()
        if not principal:
            await _drain(receive)
            await _plain(send, 400, "missing X-Principal header")
            return
        try:
            app = await self._app_for(principal)
        except BackendError as exc:
            await _drain(receive)
            await _plain(send, 403, str(exc))
            return
        await app(scope, receive, send)

    async def _app_for(self, principal: str) -> Any:
        async with self.lock:
            if principal not in self.apps:
                s = self.settings
                server = build_server(ScriptBackend(s.db_path, s.out_dir, principal, s.today, s.defects))
                security = TransportSecuritySettings(
                    enable_dns_rebinding_protection=True, allowed_hosts=s.tools_allowed_hosts
                )
                app = server.streamable_http_app(transport_security=security)
                ready = anyio.Event()

                async def own_sessions() -> None:
                    async with server.session_manager.run():
                        ready.set()
                        await self.stopping.wait()

                self.tg.start_soon(own_sessions)
                await ready.wait()
                self.apps[principal] = app
            return self.apps[principal]

    def forget(self) -> None:
        """Drop cached per-principal servers (after a reset); new ones are built on the next request."""
        self.apps.clear()

    async def _lifespan(self, receive: Any, send: Any) -> None:
        async with anyio.create_task_group() as tg:
            self.tg = tg
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    self.stopping.set()
                    break
        await send({"type": "lifespan.shutdown.complete"})


async def _drain(receive: Any) -> None:
    while True:
        msg = await receive()
        if msg["type"] != "http.request" or not msg.get("more_body"):
            return


async def _plain(send: Any, status: int, text: str, content_type: str = "text/plain") -> None:
    body = text.encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", content_type.encode()), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    from scriptgen_agent.backend import init_db

    p = argparse.ArgumentParser(description="Harbor Mutual script tools (MCP over streamable HTTP)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9800)
    args = p.parse_args(argv)
    settings = Settings()
    if not Path(settings.db_path).exists():
        init_db(settings.db_path, settings.out_dir, settings.today)
    print(f"Harbor Mutual script tools on http://{args.host}:{args.port}/mcp ({settings.db_path})")
    # one tool server per database: replicas would each write their own copy (scale the agent tier instead)
    with single_writer(settings.db_path):
        uvicorn.run(PrincipalRouter(settings), host=args.host, port=args.port, log_level="warning", lifespan="on")


if __name__ == "__main__":
    main()
