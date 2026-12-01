"""Shadow traffic: serve every request from the stable build and mirror it to a candidate build, recording both.

    python -m insurance_copilot.shadow --primary http://chat-stable:8000 --candidate http://chat-candidate:8000 \\
        --listen 0.0.0.0:8800 --log-dir /logs

Clients talk to the mirror as if it were the assistant. Each request goes to both builds at the same time; the client
gets the stable build's response, and the pair is appended to ``<log-dir>/shadow.jsonl`` (schema
``harbor.chat.shadow/v1``):

    {"schema", "id", "at", "method", "path", "query", "request": <JSON body or text>,
     "primary": {"status", "ms", "body"}, "candidate": {"status", "ms", "body"} | {"error"},
     "same_status", "same_reply"}

``same_reply`` compares the "reply" field of JSON bodies (the /sandbox/chat answer) and is null when there is none.
Mirroring suits stateless requests: /sandbox/chat (a caller-chosen conversation key reaches both builds), /sandbox/*
and the read-only /api routes. Browser chats (login cookie + WebSocket) go to the stable build only: each build issues
its own session cookies, so they are not mirrored.

    GET /_shadow/health        {"status": "ok", "primary", "candidate"}
    GET /_shadow/records?n=50  the last n records
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

SCHEMA = "harbor.chat.shadow/v1"
HOP_HEADERS = {"host", "content-length", "connection", "keep-alive", "transfer-encoding", "upgrade", "accept-encoding"}
TIMEOUT_S = 300.0


def _body(content: bytes) -> Any:
    try:
        return json.loads(content)
    except ValueError:
        return content.decode("utf-8", "replace")


def _reply(body: Any) -> Any:
    return body.get("reply") if isinstance(body, dict) else None


class Mirror:
    def __init__(self, primary: str, candidate: str, log_dir: Path | str, transport: Any = None):
        self.primary, self.candidate = primary.rstrip("/"), candidate.rstrip("/")
        self.log = Path(log_dir) / "shadow.jsonl"
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.client = httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport)
        self.write_lock = asyncio.Lock()

    async def _send(self, base: str, request: Request, content: bytes) -> tuple[httpx.Response | None, float, str]:
        headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
        start = time.perf_counter()
        try:
            resp = await self.client.request(request.method, base + request.url.path, params=request.query_params,
                                             headers=headers, content=content)
            return resp, round((time.perf_counter() - start) * 1000, 1), ""
        except httpx.HTTPError as exc:
            return None, round((time.perf_counter() - start) * 1000, 1), f"{type(exc).__name__}: {exc}"

    async def forward(self, request: Request) -> Response:
        content = await request.body()
        (p_resp, p_ms, p_err), (c_resp, c_ms, c_err) = await asyncio.gather(
            self._send(self.primary, request, content), self._send(self.candidate, request, content))
        p_body = _body(p_resp.content) if p_resp is not None else None
        c_body = _body(c_resp.content) if c_resp is not None else None
        record = {
            "schema": SCHEMA, "id": uuid.uuid4().hex, "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "method": request.method, "path": request.url.path, "query": str(request.query_params),
            "request": _body(content) if content else None,
            "primary": ({"status": p_resp.status_code, "ms": p_ms, "body": p_body} if p_resp is not None
                        else {"error": p_err, "ms": p_ms}),
            "candidate": ({"status": c_resp.status_code, "ms": c_ms, "body": c_body} if c_resp is not None
                          else {"error": c_err, "ms": c_ms}),
            "same_status": (p_resp is not None and c_resp is not None and p_resp.status_code == c_resp.status_code),
            "same_reply": (_reply(p_body) == _reply(c_body)) if _reply(p_body) is not None else None,
        }
        async with self.write_lock:
            with self.log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        if p_resp is None:
            return JSONResponse({"error": f"stable build unreachable: {p_err}"}, status_code=502)
        headers = {k: v for k, v in p_resp.headers.items() if k.lower() not in HOP_HEADERS | {"content-encoding"}}
        return Response(p_resp.content, status_code=p_resp.status_code, headers=headers)

    async def health(self, request: Request) -> Response:
        return JSONResponse({"status": "ok", "primary": self.primary, "candidate": self.candidate})

    async def records(self, request: Request) -> Response:
        n = int(request.query_params.get("n", "50"))
        lines = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        return JSONResponse({"records": [json.loads(line) for line in lines[-n:]] if n > 0 else []})

    def app(self) -> Starlette:
        methods = ["GET", "POST", "PUT", "PATCH", "DELETE"]
        return Starlette(routes=[Route("/_shadow/health", self.health), Route("/_shadow/records", self.records),
                                 Route("/{path:path}", self.forward, methods=methods)])


def main(argv: list[str] | None = None) -> None:  # pragma: no cover - starts a server
    import uvicorn

    p = argparse.ArgumentParser(description="Mirror traffic to a candidate build and record both responses.")
    p.add_argument("--primary", required=True, help="stable build base URL (serves the client)")
    p.add_argument("--candidate", required=True, help="candidate build base URL (shadow)")
    p.add_argument("--listen", default="127.0.0.1:8800")
    p.add_argument("--log-dir", default="data/shadow-logs")
    a = p.parse_args(argv)
    host, port = a.listen.rsplit(":", 1)
    print(f"Shadow mirror on http://{a.listen}: {a.primary} (served) + {a.candidate} (shadow) -> {a.log_dir}")
    uvicorn.run(Mirror(a.primary, a.candidate, a.log_dir).app(), host=host, port=int(port), log_level="warning")


if __name__ == "__main__":  # pragma: no cover
    main()
