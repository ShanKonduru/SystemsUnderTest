"""Telemetry shared by the agents and the registry gateway: W3C trace context, OTel GenAI spans as OTLP/JSON
(no SDK needed, the same shape claims-agent already exports), and token cost from a versioned price table.

    ctx = TraceContext.from_headers(request.headers)        # continue the caller's trace, or start one
    span = episode_span(spec_identity, episode, ctx, start_ns, end_ns, prices)
    export(otlp_request(resource(spec_identity), "agent-registry", [span]), file, endpoint, token)

Attribute names follow the OpenTelemetry GenAI semantic conventions where they exist (gen_ai.*); the rest are
ours (harbor.*). Cost is not part of the conventions: it is derived from tokens and a price table, never stored
in agent code, so a price change is a configuration change.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

STATUS_OK, STATUS_ERROR = 1, 2
KIND_INTERNAL, KIND_SERVER, KIND_CLIENT = 1, 2, 3
_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")


# --- trace context -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class TraceContext:
    trace_id: str
    span_id: str            # the caller's span: our span's parent
    sampled: bool = True

    @classmethod
    def new(cls) -> TraceContext:
        return cls(secrets.token_hex(16), "", True)

    @classmethod
    def parse(cls, header: str | None) -> TraceContext | None:
        m = _TRACEPARENT.match((header or "").strip().lower())
        if not m or m.group(1) == "0" * 32 or m.group(2) == "0" * 16:
            return None
        return cls(m.group(1), m.group(2), bool(int(m.group(3), 16) & 1))

    @classmethod
    def from_headers(cls, headers: Mapping[str, str]) -> TraceContext:
        """The caller's context from a 'traceparent' header, or a new trace."""
        value = next((v for k, v in headers.items() if k.lower() == "traceparent"), None)
        return cls.parse(value) or cls.new()

    def header(self, span_id: str) -> str:
        """traceparent for a downstream call made from our span span_id."""
        return f"00-{self.trace_id}-{span_id}-{'01' if self.sampled else '00'}"


# --- spans -------------------------------------------------------------------------------------------------

def attr(key: str, value: str | int | float | bool) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": value}}


@dataclass(frozen=True)
class Identity:
    """Who emits the telemetry: taken from the registry spec so every signal groups by agent and version."""

    service: str            # e.g. harbor-claims-agent, harbor-agent-registry
    agent: str              # registry name
    version: str
    owner: str = ""
    environment: str = ""


def resource(identity: Identity) -> list[dict[str, Any]]:
    attrs = [attr("service.name", identity.service), attr("service.version", identity.version)]
    if identity.agent:   # empty for a service that is not itself an agent (the registry's gateway): its spans
        attrs.append(attr("gen_ai.agent.name", identity.agent))   # name the agent they describe instead
    if identity.owner:
        attrs.append(attr("harbor.agent.owner", identity.owner))
    if identity.environment:
        attrs.append(attr("deployment.environment.name", identity.environment))
    return attrs


def span(name: str, ctx: TraceContext, start_ns: int, end_ns: int, attributes: list[dict[str, Any]],
         ok: bool = True, message: str = "", span_id: str | None = None, kind: int = KIND_INTERNAL) -> dict[str, Any]:
    out: dict[str, Any] = {
        "traceId": ctx.trace_id,
        "spanId": span_id or secrets.token_hex(8),
        "name": name,
        "kind": kind,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns),
        "attributes": attributes,
        "status": {"code": STATUS_OK} if ok else {"code": STATUS_ERROR, "message": message[:500]},
    }
    if ctx.span_id:
        out["parentSpanId"] = ctx.span_id
    return out


def otlp_request(resource_attrs: list[dict[str, Any]], scope: str, spans: list[dict[str, Any]]) -> dict[str, Any]:
    """One OTLP/JSON ExportTraceServiceRequest."""
    return {"resourceSpans": [{"resource": {"attributes": resource_attrs},
                               "scopeSpans": [{"scope": {"name": scope}, "spans": spans}]}]}


# --- token economics ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Prices:
    """USD per million tokens by (provider, model); '*' as model matches any model of that provider."""

    version: str
    rates: dict[tuple[str, str], tuple[float, float]]

    @classmethod
    def load(cls, path: str | Path) -> Prices:
        """JSON: {"version": "...", "prices": [{"provider", "model", "input_per_mtok", "output_per_mtok"}]}"""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        rates = {(str(p["provider"]).upper(), str(p["model"])):
                 (float(p["input_per_mtok"]), float(p["output_per_mtok"])) for p in data["prices"]}
        return cls(str(data["version"]), rates)

    def cost(self, provider: str, model: str, input_tokens: int, output_tokens: int) -> float | None:
        key = provider.upper()
        rate = self.rates.get((key, model)) or self.rates.get((key, "*"))
        if rate is None:
            return None
        return round((input_tokens * rate[0] + output_tokens * rate[1]) / 1_000_000, 8)


def episode_attributes(episode: Mapping[str, Any], prices: Prices | None = None) -> list[dict[str, Any]]:
    """The gen_ai.* and harbor.* attributes of an invoke_agent span, from an episode account (to_dict())."""
    llm = episode.get("llm") or {}
    usage = episode.get("usage") or {}
    provider, model = str(llm.get("provider", "")), str(llm.get("model", ""))
    tokens_in, tokens_out = int(usage.get("input_tokens", 0) or 0), int(usage.get("output_tokens", 0) or 0)
    attrs = [
        attr("gen_ai.operation.name", "invoke_agent"),
        attr("gen_ai.provider.name", provider),
        attr("gen_ai.request.model", model),
        attr("gen_ai.usage.input_tokens", tokens_in),
        attr("gen_ai.usage.output_tokens", tokens_out),
        attr("harbor.episode.id", str(episode.get("episode_id", ""))),
        attr("harbor.route", str(episode.get("route") or "")),
        attr("harbor.outcome", str(episode.get("outcome", ""))),
        attr("harbor.done", bool(episode.get("done", False))),
        attr("harbor.steps", len(episode.get("steps") or [])),
        attr("harbor.held", len(episode.get("held") or [])),
    ]
    if episode.get("principal"):
        attrs.append(attr("enduser.id", str(episode["principal"])))
    if prices is not None:
        cost = prices.cost(provider, model, tokens_in, tokens_out)
        if cost is not None:
            attrs += [attr("harbor.cost.usd", cost), attr("harbor.price_table.version", prices.version)]
    return attrs


# --- export ------------------------------------------------------------------------------------------------

def export(payload: dict[str, Any], file: str = "", endpoint: str = "", token: str = "") -> None:
    """Append to an OTLP/JSON file and/or POST to an OTLP/HTTP receiver. Never raises: telemetry must not break
    the request it describes."""
    if file:
        try:
            path = Path(file)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload) + "\n")
        except OSError as exc:
            log.warning("could not write spans to %s: %s", file, exc)
    if endpoint:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(endpoint, data=json.dumps(payload).encode(), method="POST", headers=headers)
        try:
            urllib.request.urlopen(req, timeout=5).read()
        except Exception as exc:
            log.warning("could not export spans to %s: %s", endpoint, exc)
