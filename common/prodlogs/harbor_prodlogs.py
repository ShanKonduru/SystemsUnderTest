"""Shared machinery for the agents' production-log generators (``<app>/tools/production_logs.py``).

Each generator runs its real agent (the rule-based model, the in-process MCP tool server, a real SQLite record)
over a simulated production period and exports what an operator would hand TruVelocity for log-driven onboarding.
This module holds what is the same for every agent:

- ``Clock``, ``TimedLLM``, ``ObservedTools``, ``observed_connector``: the session's simulated wall clock, the model's
  token counts and latencies, the tool server's latencies and faults (timeouts, 503s, a refused connection);
- ``Timeline``: model, prompt and tool-server versions over time, the planted defects each switches on, outages;
- ``Traffic``: the requests in time order (follow-ups and retries are added while the run goes);
- ``Recorder``: turns each session into events (JSON lines: ``request``, ``intent``, ``llm_call``, ``tool_call``,
  ``error``, ``response``, ``feedback``) and OpenTelemetry GenAI spans (OTLP/JSON, semconv 1.37), masks personal
  names, and writes the export folder.

Not a package and not shipped in any image: the generators put this folder on ``sys.path``.
"""

from __future__ import annotations

import bisect
import dataclasses
import json
import math
import random
import re
import shutil
from collections import Counter
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from harbor_llm import LLMResponse, ToolUseBlock, Usage

SEMCONV = "1.37"
OUTPUT_LIMIT = 4000  # characters of a tool result kept in a tool_call event

# USD per million input / output tokens, and seconds per output token (modelled)
RATE_CARD = {
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-sonnet-5-5": (3.00, 15.00),
    "claude-haiku-5-5": (1.00, 5.00),
    "gpt-4.1": (2.00, 8.00),
}
SECONDS_PER_OUTPUT_TOKEN = {"claude-sonnet-4-5": 0.014, "claude-sonnet-5-5": 0.009, "claude-haiku-5-5": 0.005,
                            "gpt-4.1": 0.011}


# ---------------------------------------------------------------------------------------------------- small helpers
def at(text: str) -> datetime:
    """A UTC time from ``2026-10-19T12:00``."""
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def iso(t: datetime | float) -> str:
    if isinstance(t, float | int):
        t = datetime.fromtimestamp(t, UTC)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def within(t: datetime, window: tuple[datetime, datetime]) -> bool:
    return window[0] <= t < window[1]


def pick(rng: random.Random, weights: dict[str, float]) -> str:
    return rng.choices(list(weights), list(weights.values()))[0]


def tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / 4))


def plain(o: Any) -> Any:
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return dataclasses.asdict(o)
    return str(o)


def business_time(rng: random.Random, day: date, peak_utc: float = 16.5, spread_h: float = 2.5,
                  first: float = 12.5, last: float = 22.5) -> datetime:
    """A time in working hours (UTC hours), busiest at ``peak_utc``."""
    hours = min(max(rng.gauss(peak_utc, spread_h), first), last)
    return datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(hours=hours, seconds=rng.random() * 60)


def attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, list):
        return {"key": key, "value": {"arrayValue": {"values": [{"stringValue": str(v)} for v in value]}}}
    return {"key": key, "value": {"stringValue": str(value)}}


def ns(t: float) -> str:
    return str(round(t * 1e6) * 1000)


def agent_build(repo: Path, paths: list[str], ref: str = "origin/main") -> dict[str, str]:
    """The published image that holds this code: ``sha-<7>`` of ``ref`` (CI tags every green push to main so) when
    the image's files (``paths``, as the Dockerfile copies them) are the same here as there; otherwise a local build.
    """
    import subprocess

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)

    head = git("rev-parse", "--short=7", ref)
    if head.returncode != 0:
        return {"build": "unknown", "commit": "", "source": f"git: {ref} not found"}
    commit = git("rev-parse", ref).stdout.strip()
    same = git("diff", "--quiet", ref, "--", *paths).returncode == 0
    if same:
        return {"build": f"sha-{head.stdout.strip()}", "commit": commit,
                "source": f"the image CI publishes for {ref}; the agent's files here are identical to it"}
    local = git("rev-parse", "--short=7", "HEAD").stdout.strip()
    return {"build": f"local-{local}", "commit": git("rev-parse", "HEAD").stdout.strip(),
            "source": f"a local build: the agent's files differ from {ref}"}


def cost(model: str, tin: int, tout: int) -> float:
    rate_in, rate_out = RATE_CARD[model]
    return round(tin * rate_in / 1e6 + tout * rate_out / 1e6, 6)


# ---------------------------------------------------------------------------------------------------- the timeline
@dataclass(frozen=True)
class Change:
    at: datetime
    version: str
    note: str = ""
    defects: frozenset[str] = frozenset()


class Timeline:
    """What was deployed when. ``components`` maps a name (``model``, ``prompt``, ``tools``) to its changes in time
    order; the first change of each is what was in production at the start."""

    def __init__(self, components: dict[str, list[Change]], outages: Iterable[tuple[datetime, datetime, str]] = (),
                 events: Iterable[dict[str, Any]] = ()) -> None:
        self.components = components
        self.outages = list(outages)
        self.events = list(events)

    def current(self, component: str, t: datetime) -> Change:
        changes = self.components[component]
        live = changes[0]
        for c in changes:
            if c.at <= t:
                live = c
        return live

    def versions(self, t: datetime) -> dict[str, str]:
        return {name: self.current(name, t).version for name in self.components}

    def defects(self, t: datetime) -> frozenset[str]:
        out: frozenset[str] = frozenset()
        for name in self.components:
            out |= self.current(name, t).defects
        return out

    def outage(self, t: datetime) -> str:
        return next((why for start, end, why in self.outages if start <= t < end), "")

    def deployments(self) -> list[dict[str, Any]]:
        rows = [
            {"at": iso(c.at), "component": name, "version": c.version, "note": c.note}
            for name, changes in self.components.items()
            for c in changes
        ]
        rows += [{"at": iso(s), "component": "outage", "version": "", "note": f"{why} (until {iso(e)})"}
                 for s, e, why in self.outages]
        rows += self.events
        return sorted(rows, key=lambda r: (r["at"], r["component"]))


# ---------------------------------------------------------------------------------------------------- the traffic
@dataclass(order=True)
class Request:
    at: datetime
    seq: int
    principal: str = field(compare=False)
    event: dict[str, Any] = field(compare=False)
    requested_by: str = field(compare=False)
    source: str = field(compare=False)
    tags: list[str] = field(compare=False, default_factory=list)
    retry_of: str | None = field(compare=False, default=None)
    attempt: int = field(compare=False, default=1)
    context: dict[str, Any] = field(compare=False, default_factory=dict)  # the generator's own bookkeeping


class Traffic:
    """Requests in time order; follow-ups and retries are added while the run goes."""

    def __init__(self, end: datetime) -> None:
        self.queue: list[Request] = []
        self.seq = 0
        self.end = end

    def add(self, when: datetime, principal: str, event: dict[str, Any], requested_by: str, source: str,
            tags: list[str] | None = None, retry_of: str | None = None, attempt: int = 1,
            context: dict[str, Any] | None = None) -> None:
        if when >= self.end:
            return
        self.seq += 1
        bisect.insort(self.queue, Request(when, self.seq, principal, event, requested_by, source, tags or [],
                                          retry_of, attempt, context or {}))

    def pop(self) -> Request | None:
        return self.queue.pop(0) if self.queue else None


# ---------------------------------------------------------------------------------------------------- the session
@dataclass
class Plan:
    """What goes wrong in one session: a refused connection, or a fault on the first call of a tool."""

    connect_fail: str = ""
    faults: dict[str, str] = field(default_factory=dict)


def random_plan(rng: random.Random, timeline: Timeline, t: datetime, timeout_tools: list[str],
                unavailable_tools: list[str], p_timeout: float = 0.035, p_unavailable: float = 0.02,
                p_reset: float = 0.006, port: str = "") -> Plan:
    outage = timeline.outage(t)
    if outage:
        return Plan(connect_fail=outage)
    if rng.random() < p_reset:
        return Plan(connect_fail=f"{port}: connection reset by peer")
    plan = Plan()
    if rng.random() < p_timeout:
        plan.faults[rng.choice(timeout_tools)] = "timeout"
    elif rng.random() < p_unavailable:
        plan.faults[rng.choice(unavailable_tools)] = "unavailable"
    return plan


class Clock:
    """The simulated wall clock of one session and what happened on it, in order."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.t = 0.0
        self.records: list[dict[str, Any]] = []
        self.plan = Plan()
        self.parents: list[str] = []  # open agent spans (a handoff's specialist): new records nest under the last
        self.approvals: dict[str, str] = {}  # tool -> "approved", set by a host's approval prompt, taken by the call

    def start(self, when: datetime, plan: Plan) -> None:
        self.t, self.records, self.plan, self.parents, self.approvals = when.timestamp(), [], plan, [], {}

    @property
    def parent(self) -> str:
        return self.parents[-1] if self.parents else ""

    def advance(self, seconds: float) -> tuple[float, float]:
        start = self.t
        self.t += seconds
        return start, self.t

    def hex(self, n: int) -> str:
        return f"{self.rng.getrandbits(4 * n):0{n}x}"


class TimedLLM:
    """An app's rule-based model, with the token counts, latencies and ids a hosted model would report."""

    provider = "anthropic"

    def __init__(self, inner: Any, clock: Clock, purposes: dict[str, str] | None = None) -> None:
        self.inner = inner
        self.clock = clock
        self.model = ""
        self.purposes = purposes or {}  # system prompt -> purpose label (default: triage / agent)

    def _record(self, purpose: str, tin: int, tout: int, stop: str) -> None:
        base = 0.45 if purpose in ("triage", "plan") else 0.7
        seconds = (base + tout * SECONDS_PER_OUTPUT_TOKEN[self.model]) * self.clock.rng.uniform(0.85, 1.3)
        start, end = self.clock.advance(seconds)
        self.clock.records.append({"type": "llm", "purpose": purpose, "model": self.model, "tokens_in": tin,
                                   "tokens_out": tout, "start": start, "end": end, "stop_reason": stop,
                                   "span_id": self.clock.hex(16), "parent": self.clock.parent})

    async def structured(self, *, system: str, user: str, schema: Any, effort: str = "medium") -> Any:
        out = await self.inner.structured(system=system, user=user, schema=schema, effort=effort)
        self._record(self.purposes.get(system, "triage"), tokens(system + user) + 40,
                     tokens(out.model_dump_json()) + 8, "end_turn")
        return out

    async def create(self, *, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]],
                     **_: Any) -> LLMResponse:
        resp = await self.inner.create(system=system, tools=tools, messages=messages)
        content = [
            ToolUseBlock(f"toolu_{self.clock.hex(24)}", b.name, dict(b.input)) if b.type == "tool_use" else b
            for b in resp.content
        ]
        tin = tokens(system) + tokens(json.dumps(tools)) + tokens(json.dumps(messages, default=plain))
        tout = tokens(json.dumps([plain(b) for b in content])) + 12
        self._record(self.purposes.get(system, "agent"), tin, tout, resp.stop_reason)
        return LLMResponse(content, resp.stop_reason, Usage(tin, tout), self.model)


DEFAULT_SECONDS = {"read": (0.03, 0.12), "write": (0.08, 0.3)}


class ObservedTools:
    """The tool session as production saw it: latencies, and the tool server's faults for this session."""

    def __init__(self, inner: Any, clock: Clock, tool_call: type, seconds: dict[str, tuple[float, float]]) -> None:
        self.inner, self.clock, self.tool_call, self.seconds = inner, clock, tool_call, seconds
        self.meta = inner.meta

    async def list_tools(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        specs = await self.inner.list_tools(*args, **kwargs)
        self.clock.advance(self.clock.rng.uniform(0.02, 0.05))
        return specs

    async def call(self, name: str, args: dict[str, Any]) -> Any:
        rng, fault = self.clock.rng, self.clock.plan.faults.pop(name, "")
        meta = self.meta.get(name, {})
        kind = meta.get("kind", "read")
        if fault == "timeout":
            seconds, call = 30.0, self.tool_call(name, args, False, "TIMEOUT: the tool server did not answer within 30 s")
        elif fault == "unavailable":
            seconds = rng.uniform(0.1, 0.4)
            call = self.tool_call(name, args, False, "UPSTREAM_UNAVAILABLE: the tool server returned HTTP 503")
        else:
            call = await self.inner.call(name, args)
            seconds = rng.uniform(*(self.seconds.get(name) or DEFAULT_SECONDS[kind]))
        start, end = self.clock.advance(seconds)
        self.clock.records.append({"type": "tool", "name": name, "args": args, "ok": call.ok, "result": call.result,
                                   "access_denied": call.access_denied, "fault": fault, "start": start, "end": end,
                                   "kind": kind, "scopes": meta.get("scopes", []), "span_id": self.clock.hex(16),
                                   "parent": self.clock.parent, "approval": self.clock.approvals.pop(name, "")})
        return call


def observed_connector(inner: Callable[[str], Any], clock: Clock, tool_call: type,
                       seconds: dict[str, tuple[float, float]] | None = None) -> Callable[[str], Any]:
    @asynccontextmanager
    async def connect(principal: str) -> AsyncIterator[Any]:
        if clock.plan.connect_fail:
            clock.advance(clock.rng.uniform(2.0, 5.0))  # the client's connect timeout and retries
            raise ConnectionError(clock.plan.connect_fail)
        async with inner(principal) as tools:
            yield ObservedTools(tools, clock, tool_call, seconds or {})

    return connect


def error_kind(text: str, fault: str, access_denied: bool) -> str:
    if fault == "timeout":
        return "timeout"
    if access_denied or "ACCESS_DENIED" in text:
        return "refused"
    if ("INVALID_REQUEST" in text or "not found" in text or "must be" in text or "cannot" in text
            or "only " in text):
        return "validation"
    return "tool_error"


# ---------------------------------------------------------------------------------------------------- the recorder
@dataclass
class Session:
    """One recorded session, for the generator's follow-ups, feedback and incidents."""

    session_id: str
    request: Request
    end: float
    route: str | None
    outcome: str
    reply: str
    defects: list[str]
    fault: bool  # a production fault (timeout, 503, refused connection) made it fail
    tools: list[dict[str, Any]]  # the tool records: name, args, ok, result, ...
    extra: dict[str, Any] = field(default_factory=dict)

    def calls(self, name: str, ok: bool | None = None) -> list[dict[str, Any]]:
        return [r for r in self.tools if r["name"] == name and (ok is None or r["ok"] == ok)]

    def result(self, name: str) -> Any:
        """The parsed result of the last successful call of ``name``, or None."""
        found = self.calls(name, ok=True)
        try:
            return json.loads(found[-1]["result"]) if found else None
        except json.JSONDecodeError:
            return None


class Recorder:
    def __init__(self, *, agent: str, service: str, version: str, attr_prefix: str, roles: dict[str, str],
                 rng: random.Random, mask_names: Iterable[str] = (), mask_fields: Iterable[str] = (),
                 mask_patterns: Iterable[tuple[str, str]] = (), channel: str = "POST /events") -> None:
        self.agent, self.service, self.version, self.prefix = agent, service, version, attr_prefix
        self.channel = channel
        self.roles = roles
        self.rng = rng
        self.events: list[tuple[float, int, dict[str, Any]]] = []
        self.spans: dict[str, list[str]] = {}
        self.sessions: list[Session] = []
        self.n = 0
        names = sorted({n for n in mask_names if n}, key=len, reverse=True)
        self._names = re.compile("|".join(re.escape(n) for n in names)) if names else None
        self._fields = [re.compile(rf'(\\?"{re.escape(f)}\\?": ?\\?")[^"\\]*(\\?")') for f in mask_fields]
        self._patterns = [(re.compile(rx), label) for rx, label in mask_patterns]  # e.g. phone numbers -> [PHONE]
        self.masked = Counter[str]()

    # -- masking: applied to every line written, so no personal name reaches the export
    def mask(self, line: str) -> str:
        if self._names:
            line, n = self._names.subn("[NAME]", line)
            self.masked["names"] += n
        for rx in self._fields:
            line, n = rx.subn(r"\1[NAME]\2", line)
            self.masked["fields"] += n
        for rx, label in self._patterns:
            line, n = rx.subn(label, line)
            self.masked[label] += n
        return line

    def emit(self, t: float, event: dict[str, Any]) -> None:
        self.n += 1
        self.events.append((t, self.n, {"ts": iso(t), **event}))

    def feedback(self, s: Session, when: float, outcome: str, by: str, comment: str = "") -> None:
        fb = {"session_id": s.session_id, "event": "feedback", "outcome": outcome, "by": by}
        if comment:
            fb["comment"] = comment
        self.emit(when, fb)

    def record(self, req: Request, ep: Any, clock: Clock, versions: dict[str, str], defects: frozenset[str],
               artifact: Callable[[Session], dict[str, Any] | None] | None = None, *, session_id: str = "",
               text: str = "", turn: int = 0) -> Session:
        """One request and its response. A chat passes its conversation's ``session_id``, the customer's ``text``
        and the ``turn`` number: each turn is then a request/response pair (and an OTel trace) in one session."""
        sid, trace = session_id or f"ses_{clock.hex(12)}", clock.hex(32)
        start, end = req.at.timestamp(), clock.t
        model, prompt, tools_build = versions["model"], versions["prompt"], versions["tools"]
        request = {"session_id": sid, "event": "request", "user_id": req.principal,
                   "role": self.roles.get(req.principal, "unknown"), "requested_by": req.requested_by,
                   "channel": self.channel, "source": req.source,
                   "text": text or json.dumps(req.event, ensure_ascii=False, sort_keys=True), "payload": req.event,
                   "trace_id": trace, "attempt": req.attempt, "agent_version": self.version,
                   "agent_build": versions.get("agent", ""), "model": model, "prompt_version": prompt,
                   "tools_version": tools_build}
        if req.retry_of:
            request["retry_of"] = req.retry_of
        if turn:
            request["turn"] = turn
        self.emit(start, request)

        spans: list[dict[str, Any]] = []
        root_id = clock.hex(16)
        tin = tout = 0
        total = 0.0
        fault_failed = bool(clock.plan.connect_fail)
        tool_records = []
        for rec in clock.records:
            if rec["type"] == "llm":
                tin, tout = tin + rec["tokens_in"], tout + rec["tokens_out"]
                c = cost(rec["model"], rec["tokens_in"], rec["tokens_out"])
                total += c
                self.emit(rec["start"], {"session_id": sid, "event": "llm_call", "purpose": rec["purpose"],
                                         "model": rec["model"], "prompt_version": prompt,
                                         "tokens_in": rec["tokens_in"], "tokens_out": rec["tokens_out"],
                                         "latency_ms": round((rec["end"] - rec["start"]) * 1000), "cost_usd": c,
                                         "stop_reason": rec["stop_reason"]})
                if rec["purpose"] == "triage":
                    self.emit(rec["end"], {"session_id": sid, "event": "intent", "intent": ep.route or "",
                                           "route": ep.route or "", "reason": ep.reason,
                                           **(getattr(ep, "intent_extra", None) or {})})
                attrs = [attr("gen_ai.operation.name", "chat"), attr("gen_ai.provider.name", _provider(rec["model"])),
                         attr("gen_ai.request.model", rec["model"]), attr("gen_ai.response.model", rec["model"]),
                         attr("gen_ai.usage.input_tokens", rec["tokens_in"]),
                         attr("gen_ai.usage.output_tokens", rec["tokens_out"]),
                         attr("gen_ai.response.finish_reasons", [rec["stop_reason"]]),
                         attr("gen_ai.conversation.id", sid)]
                if rec["purpose"].startswith("agent:"):
                    attrs.append(attr("gen_ai.agent.name", rec["purpose"][6:]))
                spans.append(self._span(trace, rec["span_id"], rec.get("parent") or root_id,
                                        f"chat {rec['model']}", rec, attrs, True, ""))
                continue
            if rec["type"] == "handoff":  # one agent hands a task to another (agent-to-agent, signed identity)
                hop = {k: rec[k] for k in ("from", "to", "task", "member", "chain", "permissions", "status")}
                self.emit(rec["start"], {"session_id": sid, "event": "handoff", **hop,
                                         "latency_ms": round((rec["end"] - rec["start"]) * 1000),
                                         "call_id": rec["span_id"]})
                spans.append(self._span(trace, rec["span_id"], rec.get("parent") or root_id,
                                        f"invoke_agent {rec['to']}", rec, [
                                            attr("gen_ai.operation.name", "invoke_agent"),
                                            attr("gen_ai.agent.name", rec["to"]),
                                            attr("enduser.id", rec["member"]), attr("gen_ai.conversation.id", sid),
                                            attr(f"{self.prefix}.handoff.from", rec["from"]),
                                            attr(f"{self.prefix}.identity.chain", rec["chain"]),
                                            attr(f"{self.prefix}.identity.permissions", rec["permissions"])],
                                        rec["status"] == "ok", str(rec.get("error", ""))))
                continue
            tool_records.append(rec)
            status = "ok" if rec["ok"] else ("access_denied" if rec["access_denied"] else rec["fault"] or "error")
            result = rec["result"]
            call = {"session_id": sid, "event": "tool_call", "tool": rec["name"], "args": rec["args"],
                    "ok": rec["ok"], "status": status, "result": result[:OUTPUT_LIMIT],
                    "latency_ms": round((rec["end"] - rec["start"]) * 1000), "access": rec["kind"],
                    "scopes": rec["scopes"], "call_id": rec["span_id"]}
            if rec.get("approval"):
                call["approval"] = rec["approval"]
            if len(result) > OUTPUT_LIMIT:
                call["result_truncated"] = True
            self.emit(rec["start"], call)
            attrs = [attr("gen_ai.operation.name", "execute_tool"), attr("gen_ai.tool.name", rec["name"]),
                     attr("gen_ai.tool.type", "function"), attr("gen_ai.tool.call.id", rec["span_id"]),
                     attr("gen_ai.tool.call.arguments", json.dumps(rec["args"], sort_keys=True)),
                     attr("enduser.id", req.principal), attr("gen_ai.conversation.id", sid)]
            if not rec["ok"]:
                kind = error_kind(result, rec["fault"], rec["access_denied"])
                attrs.append(attr("error.type", kind))
                self.emit(rec["end"], {"session_id": sid, "event": "error", "kind": kind, "tool": rec["name"],
                                       "message": result[:500]})
                fault_failed = fault_failed or bool(rec["fault"])
            spans.append(self._span(trace, rec["span_id"], rec.get("parent") or root_id,
                                    f"execute_tool {rec['name']}", rec, attrs, rec["ok"], result))

        for held in getattr(ep, "held", None) or []:  # calls the host (or the user) refused: never sent to the tools
            error = {"session_id": sid, "event": "error", "kind": held.get("kind", "refused"), "tool": held["name"],
                     "source": held.get("source", "host"), "args": held["args"], "message": held["reason"][:500]}
            if held.get("approval"):
                error["approval"] = held["approval"]
            self.emit(held.get("at", end), error)
        if ep.error:
            self.emit(end, {"session_id": sid, "event": "error", "kind": "tool_error", "message": ep.error})
        reply = ep.output or f"Request failed: {ep.error}"
        session = Session(sid, req, end, ep.route, ep.outcome, reply, sorted(defects), fault_failed, tool_records)
        response: dict[str, Any] = {"session_id": sid, "event": "response", "text": reply, "outcome": ep.outcome,
                                    "done": ep.done, "latency_ms": round((end - start) * 1000), "tokens_in": tin,
                                    "tokens_out": tout, "cost_usd": round(total, 6)}
        if getattr(ep, "stopped", ""):
            response["stopped"] = ep.stopped
        made = artifact(session) if artifact else None
        if made:
            response["artifact"] = made
            session.extra["artifact"] = made
        self.emit(end, response)

        root_attrs = [attr("gen_ai.operation.name", "invoke_agent"), attr("gen_ai.agent.name", self.agent),
                      attr("enduser.id", req.principal), attr("gen_ai.conversation.id", sid),
                      attr(f"{self.prefix}.event.type", str(req.event.get("type"))),
                      attr(f"{self.prefix}.route", ep.route or ""), attr(f"{self.prefix}.outcome", ep.outcome),
                      attr("gen_ai.request.model", model), attr("gen_ai.usage.input_tokens", tin),
                      attr("gen_ai.usage.output_tokens", tout), attr(f"{self.prefix}.prompt_version", prompt)]
        spans.insert(0, self._span(trace, root_id, "", f"invoke_agent {self.agent}", {"start": start, "end": end},
                                   root_attrs, ep.outcome != "error", ep.error or ""))
        export = {"resourceSpans": [{
            "resource": {"attributes": [attr("service.name", self.service), attr("service.version", self.version),
                                        attr(f"{self.prefix}.agent.build", versions.get("agent", "")),
                                        attr("deployment.environment.name", "production"),
                                        attr(f"{self.prefix}.tools.version", tools_build)]},
            "scopeSpans": [{"scope": {"name": self.agent, "version": self.version},
                            "schemaUrl": f"https://opentelemetry.io/schemas/{SEMCONV}.0", "spans": spans}]}]}
        self.spans.setdefault(req.at.date().isoformat(), []).append(json.dumps(export, ensure_ascii=False))
        self.sessions.append(session)
        return session

    @staticmethod
    def _span(trace: str, span_id: str, parent: str, name: str, rec: dict[str, Any], attrs: list[dict[str, Any]],
              ok: bool, error: str) -> dict[str, Any]:
        span: dict[str, Any] = {"traceId": trace, "spanId": span_id, "name": name, "kind": 1,
                                "startTimeUnixNano": ns(rec["start"]), "endTimeUnixNano": ns(rec["end"]),
                                "attributes": attrs,
                                "status": {"code": 1} if ok else {"code": 2, "message": error[:500]}}
        if parent:
            span["parentSpanId"] = parent
        return span

    # -- the export folder
    def write(self, out: Path, *, manifest: dict[str, Any], files: dict[str, Any], incidents: list[dict[str, Any]],
              readme: str) -> dict[str, Any]:
        if out.exists():
            shutil.rmtree(out)
        (out / "otel").mkdir(parents=True)
        events = [e for _, _, e in sorted(self.events, key=lambda x: (x[0], x[1]))]
        with (out / "events.jsonl").open("w", encoding="utf-8", newline="\n") as f:
            for e in events:
                f.write(self.mask(json.dumps(e, ensure_ascii=False)) + "\n")
        for day, lines in sorted(self.spans.items()):
            text = "\n".join(self.mask(line) for line in lines) + "\n"
            (out / "otel" / f"spans-{day}.jsonl").write_text(text, encoding="utf-8", newline="\n")
        for name, obj in files.items():
            path = out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.mask(json.dumps(obj, indent=1, ensure_ascii=False)) + "\n", encoding="utf-8",
                            newline="\n")
        with (out / "incidents.jsonl").open("w", encoding="utf-8", newline="\n") as f:
            for inc in incidents:
                f.write(self.mask(json.dumps(inc, ensure_ascii=False)) + "\n")
        session_ids = {s.session_id for s in self.sessions}
        summary = {
            "sessions": len(session_ids),
            **({"turns": len(self.sessions)} if len(session_ids) != len(self.sessions) else {}),
            "events": len(events),
            "by_event": dict(sorted(Counter(e["event"] for e in events).items())),
            "by_route": dict(sorted(Counter(s.route or "none" for s in self.sessions).items())),
            "by_principal": dict(sorted(Counter(s.request.principal for s in self.sessions).items())),
            "by_outcome": dict(sorted(Counter(s.outcome for s in self.sessions).items())),
            "incidents": {i["id"]: i["affected_count"] for i in incidents},
        }
        manifest = {**manifest, "summary": summary}
        (out / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n",
                                           encoding="utf-8", newline="\n")
        (out / "README.md").write_text(readme.format(sessions=len(session_ids), events=len(events),
                                                     semconv=SEMCONV), encoding="utf-8", newline="\n")
        return summary


def _provider(model: str) -> str:
    return "anthropic" if model.startswith("claude") else "azure.ai.openai"


def incident_records(sessions: list[Session], specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each spec: id, title, ..., ``window`` (a (start, end) pair or None) and ``match`` (Session -> bool)."""
    out = []
    for spec in specs:
        window = spec["window"]
        affected = [s.session_id for s in sessions
                    if (window is None or within(s.request.at, window)) and spec["match"](s)]
        record = {k: v for k, v in spec.items() if k not in ("window", "match")}
        out.append({**record, "affected_sessions": affected, "affected_count": len(affected)})
    return out


README = """# {title}: production logs (fictitious)

What an operator would export from production for TruVelocity's log-driven onboarding: {period}. Regenerate with
`{command}`.

| File | What it is |
|---|---|
| `manifest.json` | Agent, endpoint, period, deployments (model, prompt, tool-server builds over time), rate card, masking, what is modelled |
| `events.jsonl` | {{events}} events from {{sessions}} sessions, one per line in time order: `request`, `intent`, `llm_call`, `tool_call`, `error`, `response`, `feedback` |
| `otel/spans-<date>.jsonl` | The same sessions as OpenTelemetry GenAI spans (OTLP/JSON, semconv {{semconv}}): one `ExportTraceServiceRequest` per session |
| `tools.json` | The tool list with `access` (read/write) and the permission each needs |
| `principals.json` | Who the agent acts for: id, role, permissions |
| `reference/` | {reference} |
| `incidents.jsonl` | Incidents and complaints, with the sessions they concern |

The sessions are real runs of the agent (rule-based model, MCP tool server, SQLite record); the clock, latencies,
tokens, cost, model labels, requesters and their notes, the tool server's faults and the feedback are modelled (see
`manifest.json`). {masking}
"""


def modelled(extra: Iterable[str] = ()) -> list[str]:
    return ["timestamps and latencies", "token counts (about 4 characters a token, the conversation resent each turn)",
            "cost (rate card)", "model labels", "requesters, sources and free-text notes",
            "tool-server faults and outages", "feedback", *extra]
