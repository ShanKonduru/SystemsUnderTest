"""Settings, from the environment (and the repository root's .env when run locally)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

try:  # local runs read the repo's .env; containers get the environment from compose
    from dotenv import load_dotenv

    for _folder in (PROJECT_ROOT, *PROJECT_ROOT.parents):
        if (_folder / ".env").exists():
            load_dotenv(_folder / ".env", override=False)
            break
except ImportError:  # pragma: no cover
    pass


def parse_agents(value: str) -> dict[str, str]:
    """'claims=http://claims-agent:8100, expense=http://expense-agent:8700' -> {name: base url}."""
    out: dict[str, str] = {}
    for item in value.split(","):
        name, sep, url = item.strip().partition("=")
        if not item.strip():
            continue
        if not sep or not name.strip() or not url.strip():
            raise ValueError(f"REGISTRY_AGENTS entry {item.strip()!r} must be name=url")
        out[name.strip()] = url.strip().rstrip("/")
    return out


def _float(name: str, default: str) -> float:
    return float(os.environ.get(name, default))


@dataclass
class Settings:
    # the agents to list: name=base url, comma-separated (the registry reads each one's card and health)
    agents: dict[str, str] = field(default_factory=lambda: parse_agents(os.environ.get("REGISTRY_AGENTS", "")))
    # the gateway (POST /agents/{name}/events) refuses everything while this is empty
    token: str = field(default_factory=lambda: os.environ.get("REGISTRY_TOKEN", ""))
    poll_seconds: float = field(default_factory=lambda: _float("REGISTRY_POLL_SECONDS", "15"))
    probe_timeout: float = field(default_factory=lambda: _float("REGISTRY_PROBE_TIMEOUT_SECONDS", "5"))
    # an episode with a real model can take minutes
    gateway_timeout: float = field(default_factory=lambda: _float("REGISTRY_GATEWAY_TIMEOUT_SECONDS", "300"))
    environment: str = field(default_factory=lambda: os.environ.get("REGISTRY_ENVIRONMENT", ""))
    # token economics: a versioned price table (JSON, see prices.example.json); no table, no cost attribute
    prices_file: str = field(default_factory=lambda: os.environ.get("REGISTRY_PRICES", ""))
    # gateway spans (OTLP/JSON): a file to append to and/or an OTLP/HTTP endpoint (.../v1/traces)
    otel_file: str = field(default_factory=lambda: os.environ.get("REGISTRY_OTEL_FILE", ""))
    otel_endpoint: str = field(default_factory=lambda: os.environ.get("REGISTRY_OTEL_ENDPOINT", ""))
    otel_token: str = field(default_factory=lambda: os.environ.get("REGISTRY_OTEL_TOKEN", ""))
