"""Conformance: check over HTTP that a running agent service does what its spec declares (docs/agent-sop.md).

findings = check_service(spec, client, event={"type": "..."}, principal="adjuster-07")
assert not [f for f in findings if not f.ok], findings

client is any synchronous HTTP client with get(url, headers=...) and post(url, json=..., headers=...) that
returns responses with .status_code and .json(): starlette's TestClient or an httpx.Client with a base_url.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any

from harbor_agents.spec import AgentSpec

CARD_PATH = "/.well-known/agent-card.json"


@dataclass(frozen=True)
class Finding:
    rule: str
    ok: bool
    detail: str


def _importable(target: str) -> bool:
    module, _, attr = target.partition(":")
    try:
        obj: Any = importlib.import_module(module)
        for part in attr.split(".") if attr else ():
            obj = getattr(obj, part)
    except (ImportError, AttributeError):
        return False
    return True


def check_service(spec: AgentSpec, client: Any, event: dict[str, Any] | None = None,
                  principal: str | None = None) -> list[Finding]:
    out: list[Finding] = []
    iface, ctl = spec.interface, spec.controls

    r = client.get(CARD_PATH)
    card_ok = r.status_code == 200 and r.json() == spec.card()
    out.append(Finding("S1", card_ok, f"card {CARD_PATH}: HTTP {r.status_code}"
                       + ("" if card_ok or r.status_code != 200 else ", differs from the spec")))

    r = client.get(iface.health_path)
    out.append(Finding("S7", r.status_code == 200, f"health {iface.health_path}: HTTP {r.status_code}"))
    if ctl.sandbox_token_guard:
        r = client.get("/sandbox/status")
        refused = r.status_code in (401, 403, 404)   # 404: sandbox mode switched off altogether
        out.append(Finding("S7", refused, f"/sandbox/status without token: HTTP {r.status_code}"))

    if ctl.scripted_policy:
        ok = _importable(ctl.scripted_policy)
        out.append(Finding("S8", ok, f"scripted policy {ctl.scripted_policy} importable: {ok}"))

    if iface.kind == "event" and iface.events_path:
        out.append(Finding("S5", bool(ctl.max_steps_var), f"step limit variable: {ctl.max_steps_var}"))
        if ctl.principal_from_host:
            r = client.post(iface.events_path, json={"event": event or {"type": "conformance.probe"}})
            out.append(Finding("S2", r.status_code == 400,
                               f"event without {iface.principal_header}: HTTP {r.status_code}"))
        if event is not None and principal is not None and iface.episode_path:
            r = client.post(iface.events_path, json={"event": event}, headers={iface.principal_header: principal})
            body = r.json() if r.status_code == 200 else {}
            episode_id = body.get("episode_id")
            ok = r.status_code == 200 and bool(episode_id)
            detail = f"event with {iface.principal_header}: HTTP {r.status_code}"
            if ok:
                again = client.get(iface.episode_path.replace("{id}", str(episode_id)))
                ok = again.status_code == 200 and again.json() == body
                detail += f"; GET episode: HTTP {again.status_code}" + ("" if ok else ", differs")
            out.append(Finding("S6", ok, detail))
    return out
