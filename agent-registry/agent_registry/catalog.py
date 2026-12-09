"""The catalogue: for each configured agent, its card and health, refreshed by polling (pull, no registration)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from harbor_agents.conformance import CARD_PATH
from harbor_agents.spec import sop_params


@dataclass
class Entry:
    name: str
    url: str
    status: str = "unknown"            # up | down | unknown
    card: dict[str, Any] | None = None
    checked: float = 0.0
    problem: str = ""                  # why it is down, or what is wrong with its card

    @property
    def params(self) -> dict[str, Any]:
        return (sop_params(self.card) if self.card else None) or {}

    @property
    def interface(self) -> dict[str, Any]:
        iface = self.params.get("interface")
        return iface if isinstance(iface, dict) else {}

    def summary(self) -> dict[str, Any]:
        card = self.card or {}
        return {
            "name": self.name,
            "url": self.url,
            "status": self.status,
            "problem": self.problem,
            "checked": self.checked,
            "title": card.get("name", ""),
            "version": card.get("version", ""),
            "kind": self.interface.get("kind", ""),
            "skills": [s.get("id") for s in card.get("skills", []) if isinstance(s, dict)],
            "controls": self.params.get("controls", {}),
            "scaling": self.params.get("scaling", {}),
        }

    def detail(self) -> dict[str, Any]:
        return {**self.summary(), "card": self.card}


@dataclass
class Catalog:
    agents: dict[str, str]
    entries: dict[str, Entry] = field(init=False)

    def __post_init__(self) -> None:
        self.entries = {name: Entry(name, url) for name, url in sorted(self.agents.items())}

    async def probe(self, client: httpx.AsyncClient, entry: Entry, timeout: float) -> None:
        entry.checked = time.time()
        try:
            r = await client.get(f"{entry.url}{CARD_PATH}", timeout=timeout)
            r.raise_for_status()
            card = r.json()
            entry.card = card
            params = sop_params(card) or {}
            health = (params.get("interface") or {}).get("health_path", "/healthz")
            h = await client.get(f"{entry.url}{health}", timeout=timeout)
        except (httpx.HTTPError, ValueError) as exc:
            entry.status, entry.problem = "down", f"{type(exc).__name__}: {exc}"[:300]
            return
        if h.status_code != 200:
            entry.status, entry.problem = "down", f"health HTTP {h.status_code}"
        elif not params:
            entry.status, entry.problem = "up", "card has no SOP extension"
        elif params.get("registry_name") != entry.name:
            entry.status, entry.problem = "up", f"card says it is {params.get('registry_name')!r}"
        else:
            entry.status, entry.problem = "up", ""

    async def refresh(self, client: httpx.AsyncClient, timeout: float) -> None:
        await asyncio.gather(*(self.probe(client, e, timeout) for e in self.entries.values()))
