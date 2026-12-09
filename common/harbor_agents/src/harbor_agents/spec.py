"""AgentSpec: everything the registry knows about one agent, and the agent card built from it.

The card borrows the A2A AgentCard fields (name, description, version, provider, capabilities, default input and
output modes, skills) so A2A-aware tools can read it. The agents are not A2A protocol endpoints: their own
interface, the SOP controls they declare (docs/agent-sop.md) and their scaling facts travel in one extension.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

SOP_EXTENSION_URI = "https://github.com/ShanKonduru/SystemsUnderTest/blob/main/docs/agent-sop.md#v1"
PROVIDER = {"organization": "Harbor Mutual (fictitious demo)",
            "url": "https://github.com/ShanKonduru/SystemsUnderTest"}


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    description: str
    tags: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()


@dataclass(frozen=True)
class Interface:
    """How callers reach the agent (this repo's own interface, not A2A)."""

    kind: Literal["event", "chat"]
    principal_header: str                       # "X-Principal" or "X-Customer-Id"
    default_port: int
    events_path: str | None = "/events"         # event agents: POST {"event": {...}}
    episode_path: str | None = "/episodes/{id}"
    health_path: str = "/healthz"
    accepts: tuple[str, ...] = ()               # event types (event agents) or intents (chat)


@dataclass(frozen=True)
class Controls:
    """The SOP rules the agent declares (docs/agent-sop.md). Declarations must be true, not necessarily 'good'."""

    principal_from_host: bool = True            # S2
    least_privilege_tools: bool = True          # S3
    host_guards: bool = True                    # S4
    max_steps_var: str | None = None            # S5
    episode_account: bool = True                # S6
    otel: bool = False                          # S6
    sandbox_token_guard: bool = True            # S7
    fixed_today_var: str | None = None          # S8
    scripted_policy: str | None = None          # S8, "pkg.module:factory"
    secrets: tuple[str, ...] = ()               # S9, names only
    defects_var: str | None = None              # S10


@dataclass(frozen=True)
class Scaling:
    """S11: what can be replicated behind a load balancer, and what replicas must share."""

    agent: Literal["horizontal", "single"] = "horizontal"
    tools: Literal["horizontal", "single"] = "single"
    episode_store_var: str | None = None        # e.g. CLAIMS_EPISODE_STORE
    shared_secrets: tuple[str, ...] = ()        # must be the same on every replica
    session_affinity: Literal["none", "websocket"] = "none"


@dataclass(frozen=True)
class AgentSpec:
    name: str                                   # registry key: "claims", "desk", ...
    version: str
    title: str
    description: str
    owner: str
    interface: Interface
    controls: Controls
    scaling: Scaling
    skills: tuple[Skill, ...] = ()
    llm_override_var: str | None = None         # e.g. CLAIMS_LLM_PROVIDER
    settings: Callable[[], Any] | None = None   # () -> the app's Settings
    build: Callable[..., Any] | None = None     # (llm, settings, **kwargs) -> agent with async handle()
    app: str | None = None                      # "pkg.service:app", the ASGI app that serves it
    tags: tuple[str, ...] = field(default_factory=tuple)

    def card(self, base_url: str | None = None) -> dict[str, Any]:
        """The agent card (A2A AgentCard fields + the SOP extension), as plain JSON types."""
        interface = asdict(self.interface)
        if base_url:
            interface["url"] = base_url.rstrip("/")
        card = {
            "name": self.title,
            "description": self.description,
            "version": self.version,
            "provider": dict(PROVIDER),
            "capabilities": {
                "streaming": False,
                "pushNotifications": False,
                "extensions": [{
                    "uri": SOP_EXTENSION_URI,
                    "description": "Harbor agent interface, declared SOP controls and scaling (not an A2A endpoint)",
                    "required": False,
                    "params": {
                        "registry_name": self.name,
                        "owner": self.owner,
                        "interface": interface,
                        "controls": asdict(self.controls),
                        "scaling": asdict(self.scaling),
                        "llm_override_var": self.llm_override_var,
                        "tags": list(self.tags),
                    },
                }],
            },
            "defaultInputModes": ["application/json"],
            "defaultOutputModes": ["application/json"],
            "skills": [
                {"id": s.id, "name": s.name, "description": s.description,
                 "tags": list(s.tags), "examples": list(s.examples)}
                for s in self.skills
            ],
        }
        loaded: dict[str, Any] = json.loads(json.dumps(card))
        return loaded


def sop_params(card: dict[str, Any]) -> dict[str, Any] | None:
    """The SOP extension's params from a card (one built here or fetched), or None if it has none."""
    for ext in card.get("capabilities", {}).get("extensions", []) or []:
        if isinstance(ext, dict) and ext.get("uri") == SOP_EXTENSION_URI:
            params = ext.get("params")
            return params if isinstance(params, dict) else None
    return None
