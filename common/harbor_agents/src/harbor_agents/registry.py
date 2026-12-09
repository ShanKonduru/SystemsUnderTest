"""AgentRegistry: the specs of the agents installed in this Python environment, and a factory for them.

Specs are found three ways, and only for apps whose code is importable here (an image that ships one app sees
one agent; nothing here depends on the apps):
  1. entry points in the group "harbor.agents" (installed distributions, e.g. the expense wheel);
  2. HARBOR_AGENT_SPECS: comma-separated "pkg.module:ATTR" references;
  3. the known spec modules of this repository's agents (KNOWN_SPECS), which most apps use: they run from source.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable, Iterable
from functools import partial
from importlib.metadata import entry_points
from typing import Any

from harbor_agents.spec import AgentSpec

ENTRY_POINT_GROUP = "harbor.agents"
SPECS_VAR = "HARBOR_AGENT_SPECS"
KNOWN_SPECS = (
    "claims_agent.registry:SPEC",
    "expense_agent.registry:SPEC",
    "scriptgen_agent.registry:SPEC",
    "desk.registry:SPEC",
    "insurance_copilot.registry:SPEC",
)


def _load_ref(ref: str) -> object:
    module, _, attr = ref.strip().partition(":")
    obj: object = importlib.import_module(module)
    return getattr(obj, attr or "SPEC")


class UnknownAgentError(KeyError):
    pass


class AgentRegistry:
    def __init__(self, specs: Iterable[AgentSpec] = (), discover: bool = True) -> None:
        self._specs: dict[str, AgentSpec] = {}
        self._discover = discover
        self._discovered = False
        for spec in specs:
            self.register(spec)

    def register(self, spec: AgentSpec, replace: bool = False) -> AgentSpec:
        if spec.name in self._specs and not replace and self._specs[spec.name] is not spec:
            raise ValueError(f"agent {spec.name!r} is already registered")
        self._specs[spec.name] = spec
        return spec

    def discover(self) -> list[str]:
        """Load specs (entry points, HARBOR_AGENT_SPECS, known modules); returns the names found, in that order.
        Anything that fails to import is skipped: one broken or absent app must not hide the others."""
        loaders: list[Callable[[], object]] = [ep.load for ep in entry_points(group=ENTRY_POINT_GROUP)]
        refs = [r for r in os.environ.get(SPECS_VAR, "").split(",") if r.strip()] + list(KNOWN_SPECS)
        loaders += [partial(_load_ref, r) for r in refs]
        found: list[str] = []
        for load in loaders:
            try:
                spec = load()
            except Exception:
                continue
            if isinstance(spec, AgentSpec) and spec.name not in found:
                self.register(spec, replace=True)
                found.append(spec.name)
        self._discovered = True
        return found

    def _ensure(self) -> None:
        if self._discover and not self._discovered:
            self.discover()

    def names(self) -> list[str]:
        self._ensure()
        return sorted(self._specs)

    def specs(self) -> list[AgentSpec]:
        return [self._specs[n] for n in self.names()]

    def get(self, name: str) -> AgentSpec:
        self._ensure()
        try:
            return self._specs[name]
        except KeyError:
            raise UnknownAgentError(f"no agent {name!r}; known: {', '.join(sorted(self._specs)) or 'none'}") from None

    def cards(self, base_urls: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
        base_urls = base_urls or {}
        return {s.name: s.card(base_urls.get(s.name)) for s in self.specs()}

    def create(self, name: str, *, llm: Any = None, settings: Any = None, scripted: bool = False,
               **kwargs: Any) -> Any:
        """Build the named agent: its settings (from the environment unless given), its LLM, and the agent.

        llm: a ready model; otherwise scripted=True uses the spec's rule-based policy (offline), and the default
        is harbor_llm.make_llm with the app's override variable, exactly as the app's own service does.
        """
        spec = self.get(name)
        if spec.build is None:
            raise TypeError(f"agent {name!r} has no in-process builder")
        if settings is None and spec.settings is not None:
            settings = spec.settings()
        if llm is None:
            from harbor_llm import make_llm

            if scripted:
                policy = spec.controls.scripted_policy
                if not policy:
                    raise ValueError(f"agent {name!r} declares no scripted policy")
                llm = make_llm("SCRIPTED", env={**os.environ, "LLM_SCRIPT": policy})
            else:
                llm = make_llm(override_var=spec.llm_override_var)
        return spec.build(llm, settings, **kwargs)


registry = AgentRegistry()
