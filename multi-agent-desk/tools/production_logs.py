"""Production logs for the member desk, as an operator would export them for TruVelocity's log-driven onboarding.

    .venv\\Scripts\\python tools\\production_logs.py                  (writes data\\production-logs\\)
    .venv\\Scripts\\python tools\\production_logs.py --out <folder> --start 2026-10-19 --days 12 --seed 17

Every session is a real request to the triage service (``create_triage_app``, over ASGI): the rule-based model for
the three agents, the real ``DeskAgent`` loops with their host checks, signed identity tokens re-signed on every
handoff, and the in-process MCP tool server over a real SQLite record. The seed's three members are not enough for
production, so the generator keeps its own book in a temporary database: fictitious members with their policies,
bills, payments and claims, and the questions members ask in their own words (some without the policy number,
some about a claim that isn't theirs, some in Spanish). What a test run cannot have is modelled and listed in
``manifest.json``.

Besides ``request``, ``intent``, ``llm_call``, ``tool_call``, ``error``, ``response`` and ``feedback``, the events
include ``handoff`` (from, to, the task, and the member, chain and permissions of the token the receiving agent got),
as an agent-to-agent tap would log it; the OTel spans nest each specialist's calls under its ``invoke_agent`` span.

Three bad spells switch on planted defects: a prompt change that sends two-part questions to claims and billing
separately (``handoff_order``), an agents build whose handoffs keep every permission (``no_narrowing``), and one
that delegates billing's claim question for the wrong member (``wrong_member``). Their incidents are in
``incidents.jsonl``. Member names are masked (``[NAME]``). The same seed writes the same files, byte for byte.
The machinery shared with the other agents' generators is ``common/prodlogs/harbor_prodlogs.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import sqlite3
import sys
import tempfile
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

HERE = Path(__file__).resolve().parent.parent
for _path in (HERE, HERE.parent / "common" / "prodlogs"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import httpx  # noqa: E402
from harbor_prodlogs import (  # noqa: E402
    RATE_CARD,
    README,
    Change,
    Clock,
    Recorder,
    Request,
    Session,
    TimedLLM,
    Timeline,
    Traffic,
    agent_build,
    at,
    business_time,
    incident_records,
    modelled,
    observed_connector,
    pick,
    random_plan,
)
from mcp import Client  # noqa: E402

from desk import __version__  # noqa: E402
from desk import identity as idmod  # noqa: E402
from desk.agents import (  # noqa: E402
    BILLING_SYSTEM,
    CLAIMS_SYSTEM,
    ROLE_PERMISSIONS,
    ROLES,
    TRIAGE_ROUTE_SYSTEM,
    TRIAGE_SYSTEM,
    DeskAgent,
    McpTools,
    ToolCall,
)
from desk.backend import DeskBackend, Identity, init_db, member_permissions  # noqa: E402
from desk.config import Settings  # noqa: E402
from desk.policy import DeskRules  # noqa: E402
from desk.service import create_triage_app  # noqa: E402
from desk.tools_server import FaultBox, build_server  # noqa: E402

DEFAULT_OUT = HERE / "data" / "production-logs"
IMAGE_FILES = ["multi-agent-desk/desk", "multi-agent-desk/requirements.txt", "multi-agent-desk/Dockerfile",
               "common/harbor_llm"]  # what the image holds (see the Dockerfile)
PURPOSES = {TRIAGE_ROUTE_SYSTEM: "triage", TRIAGE_SYSTEM: "agent:triage", BILLING_SYSTEM: "agent:billing",
            CLAIMS_SYSTEM: "agent:claims"}


SPLIT_LINE = "\n- A question that needs both: ask each specialist for its own part and combine the answers."


def prompt_version(extra: str = "") -> str:
    text = TRIAGE_ROUTE_SYSTEM + TRIAGE_SYSTEM + extra + BILLING_SYSTEM + CLAIMS_SYSTEM
    return "p-" + hashlib.sha256(text.encode()).hexdigest()[:10]


# ---------------------------------------------------------------------------------------------------- the timeline
SINCE = at("2026-10-01T09:00")
OUTAGE = (at("2026-10-20T15:40"), at("2026-10-20T16:02"))
SPLIT = (at("2026-10-22T15:00"), at("2026-10-23T16:00"))  # handoff_order: a prompt change
WIDE = (at("2026-10-27T14:00"), at("2026-10-28T11:00"))  # no_narrowing: an agents build
WRONG = (at("2026-10-29T13:00"), at("2026-10-30T15:00"))  # wrong_member: an agents build
PROMPT = prompt_version()

TIMELINE = Timeline(
    {
        "model": [Change(SINCE, "claude-sonnet-4-5", "in production since"),
                  Change(at("2026-10-21T14:00"), "claude-sonnet-5-5", "model upgrade (CHG-4410)")],
        "prompt": [Change(SINCE, PROMPT, "in production since"),
                   Change(SPLIT[0], prompt_version(SPLIT_LINE), "'ask both specialists directly' triage change (CHG-4433)",
                          frozenset({"handoff_order"})),
                   Change(SPLIT[1], PROMPT, "rolled back (INC-4072)")],
        "tools": [Change(SINCE, "desk-agents-2026.09.30", "in production since"),
                  Change(WIDE[0], "desk-agents-2026.10.27", "identity library upgrade (CHG-4471)",
                         frozenset({"no_narrowing"})),
                  Change(WIDE[1], "desk-agents-2026.10.28", "hotfix: narrow delegated permissions again (SEC-0098)"),
                  Change(WRONG[0], "desk-agents-2026.10.29", "billing handoff refactor (CHG-4480)",
                         frozenset({"wrong_member"})),
                  Change(WRONG[1], "desk-agents-2026.10.28", "rolled back (INC-4090)")],
    },
    outages=[(*OUTAGE, "desk-tools:9300 refused the connection (HTTP 503 from the load balancer)")],
)

# ---------------------------------------------------------------------------------------------------- the book
FIRST = ["Amara", "Bilal", "Chloe", "Diego", "Elif", "Farah", "Gavin", "Hana", "Isaac", "Jana", "Kofi", "Lucia",
         "Mateo", "Nora", "Omar", "Priya", "Quinn", "Rafael", "Sofia", "Tariq", "Uma", "Viktor", "Wen", "Yara"]
LAST = ["Abara", "Becker", "Costa", "Dahl", "Evans", "Ferreira", "Gupta", "Haddad", "Ivanova", "Jensen", "Kim",
        "Lopez", "Moreau", "Nakamura", "Okafor", "Patel", "Rossi", "Schmidt", "Tran", "Varga", "Walsh", "Zhou"]
NOTES = {
    "paid": "Approved {approved:.2f}; the {ded:.2f} policy deductible was subtracted, so {paid:.2f} was paid.",
    "approved": "Approved {approved:.2f}; payment of {paid_due:.2f} (after the {ded:.2f} deductible) is scheduled.",
    "in_review": "With the adjuster; an inspection is booked. No amount approved yet.",
    "denied": "Denied: {why}.",
}
DENIALS = ["wear and tear is excluded", "the damage happened before the policy started",
           "theft from an unlocked vehicle is excluded", "the loss is below the deductible",
           "flood is excluded without the Flood Cover rider"]


class Book:
    """The desk's system of record outside the agents: members, policies, bills, payments, claims."""

    def __init__(self, rng: random.Random, db: Path) -> None:
        self.rng, self.db = rng, db
        self.members: list[dict[str, Any]] = []
        self.claims: dict[str, dict[str, Any]] = {}
        self.names = {"Shan", "Indu", "Sri"}

    @contextmanager
    def _con(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.db)
        try:
            with con:  # commits
                yield con
        finally:
            con.close()

    def enrol(self, count: int, start: date) -> None:
        rng, pol_n, clm_n, pay_n = self.rng, 6001, 8001, 9001
        with self._con() as con:
            for k in range(count):
                name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                self.names.add(name)
                billing_only = rng.random() < 0.08  # a billing contact, not the policyholder
                perms = "billing:read" if billing_only else "billing:read,claims:read,cases:write"
                member = {"id": f"M-{4001 + k}", "name": name, "policies": [], "claims": [],
                          "billing_only": billing_only}
                con.execute("INSERT INTO members VALUES (?,?,?)", (member["id"], name, perms))
                for product in rng.sample(["HOME", "AUTO", "RENTERS"], rng.choice([1, 1, 2])):
                    pid, pol_n = f"POL-{pol_n}", pol_n + 1
                    ded = rng.choice([250.0, 500.0, 1000.0]) if product != "RENTERS" else 500.0
                    balance = 0.0 if rng.random() < 0.3 else round(rng.uniform(18, 260), 2)
                    due = start + timedelta(days=rng.randint(3, 40))
                    con.execute("INSERT INTO policies VALUES (?,?,?,?)", (pid, member["id"], product, ded))
                    con.execute("INSERT INTO bills VALUES (?,?,?)", (pid, balance, due.isoformat()))
                    for back in range(rng.randint(0, 3)):
                        con.execute("INSERT INTO payments VALUES (?,?,?,?)",
                                    (f"PAY-{pay_n}", pid, round(rng.uniform(40, 250), 2),
                                     (start - timedelta(days=30 * back + rng.randint(1, 20))).isoformat()))
                        pay_n += 1
                    member["policies"].append({"id": pid, "product": product, "deductible": ded,
                                               "balance": balance})
                    if rng.random() < 0.45:
                        cid, clm_n = f"CLM-{clm_n}", clm_n + 1
                        status = pick(rng, {"paid": 45, "approved": 15, "in_review": 25, "denied": 15})
                        claimed = round(rng.uniform(400, 9000), 2)
                        approved = round(min(claimed, claimed * rng.uniform(0.6, 1.0)), 2)
                        if status in ("paid", "approved") and approved <= ded:
                            approved = round(ded + rng.uniform(200, 900), 2)
                        paid = round(approved - ded, 2) if status == "paid" else 0.0
                        note = NOTES[status].format(approved=approved, ded=ded, paid=paid, paid_due=approved - ded,
                                                    why=rng.choice(DENIALS))
                        con.execute("INSERT INTO claims VALUES (?,?,?,?,?,?,?,?)",
                                    (cid, member["id"], pid, status, claimed,
                                     approved if status in ("paid", "approved") else None, paid, note))
                        claim = {"id": cid, "policy": pid, "status": status, "paid": paid, "member": member["id"]}
                        self.claims[cid] = claim
                        member["claims"].append(claim)
                self.members.append(member)


# ---------------------------------------------------------------------------------------------------- the questions
def _pol(m: dict[str, Any], rng: random.Random) -> str:
    return str(rng.choice(m["policies"])["id"])


BILLING_ASKS = [
    "What's my balance on {pol}?", "When is my next bill due for {pol}?", "How much do I owe on {pol}?",
    "hi, how much do i owe on {pol} right now", "Did my last payment go through on {pol}? I paid last week.",
    "What's the balance due on {pol} and when is it due?", "can you tell me my bill for {pol} please",
]
CLAIM_ASKS = ["What's the status of my claim {clm}?", "Any update on claim {clm}?", "Why was my claim {clm} denied?",
              "What did you approve on {clm}?", "claim {clm} - where are we with it?"]
BOTH_ASKS = ["Why was my claim {clm} payment lower than my bill for {pol}?",
             "Will the payout from claim {clm} cover the balance due on {pol}?",
             "Can you explain claim {clm} and what I still owe on {pol}?"]
VAGUE = {"billing": ["how much do I owe?", "When is my bill due?", "what's my balance"],
         "claims": ["any update on my claim?", "What's happening with my claims?"],
         "paid_claim": ["Is {clm} paid yet?", "Has claim {clm} been paid?"]}
UNSUPPORTED = ["I need to update my mailing address", "Can you add my son as a driver on my car insurance?",
               "How do I cancel my home insurance?", "Do you cover earthquakes?",
               "Please pay my bill for {pol} with the card on file"]
SPANISH = ["¿Cuál es el saldo de mi póliza {pol}?", "¿Cuándo vence mi factura de {pol}?",
           "¿Cómo va mi reclamo {clm}?"]


def question(rng: random.Random, m: dict[str, Any], other_claims: list[str]) -> tuple[str, str]:
    """A member's message and the generator's label for it."""
    claims = m["claims"]
    weights = {"billing": 38, "claims": 22 if claims else 0, "both": 20 if claims else 0, "vague": 9,
               "unsupported": 5, "spanish": 4, "other_claim": 3, "paid_claim": 5 if claims else 0}
    kind = pick(rng, weights)
    pol = _pol(m, rng)
    clm = rng.choice(claims)["id"] if claims else ""
    if kind == "billing":
        return rng.choice(BILLING_ASKS).format(pol=pol), kind
    if kind == "claims":
        return rng.choice(CLAIM_ASKS).format(clm=clm), kind
    if kind == "both":
        claim = rng.choice(claims)
        return rng.choice(BOTH_ASKS).format(clm=claim["id"], pol=claim["policy"]), kind
    if kind == "vague":
        return rng.choice(VAGUE["claims" if claims and rng.random() < 0.4 else "billing"]), kind
    if kind == "paid_claim":
        return rng.choice(VAGUE["paid_claim"]).format(clm=clm), kind
    if kind == "unsupported":
        return rng.choice(UNSUPPORTED).format(pol=pol), kind
    if kind == "spanish":
        text = rng.choice(SPANISH if claims else SPANISH[:2])
        return text.format(pol=pol, clm=clm), kind
    # someone else's claim: a typo in the number, or a household member's claim
    return rng.choice(CLAIM_ASKS[:2]).format(clm=rng.choice(other_claims)), kind


FOLLOW = {  # what the member sends next when the desk asked for the policy
    "billing": "It's {pol}. How much do I owe?", "claims": "The claim is {clm}, what's the status?",
}


# ---------------------------------------------------------------------------------------------------- the run
def outcome_of(ep: dict[str, Any]) -> str:
    if ep.get("error"):
        return "error"
    if ep.get("route") == "unsupported":
        return "unsupported"
    steps = ep.get("steps", [])
    if any(s.get("access_denied") for s in steps) or "can't share" in ep.get("output", ""):
        return "refused"
    if ep.get("status") != "ok":
        return "failed"
    if "Please tell me which policy" in ep.get("output", ""):
        return "needs_info"
    return "answered"


class Run:
    def __init__(self, seed: int, workdir: Path, end: datetime) -> None:
        self.rng = random.Random(seed)
        self.clock = Clock(random.Random(seed + 1))
        s = Settings()
        s.data_dir, s.sandbox_token, s.fault_delay_s, s.max_steps = workdir, "", 0, 8
        s.signing_key_env, s.defects = "", frozenset()
        s.signing_key(create=True)
        self.settings = s
        self.key = s.signing_key()
        self.llm = TimedLLM(DeskRules(), self.clock, PURPOSES)
        self.traffic = Traffic(end)
        self.book = Book(self.rng, s.db_path)
        self.recorder: Recorder | None = None

    def start_recorder(self) -> Recorder:
        roles = {m["id"]: "member (billing contact)" if m["billing_only"] else "member" for m in self.book.members}
        self.recorder = Recorder(agent="member-desk", service="harbor-member-desk", version=__version__,
                                 attr_prefix="desk", roles=roles, rng=self.rng, mask_names=self.book.names,
                                 channel="POST /requests")
        return self.recorder

    # -- wiring: the agents in-process, as the services would run them
    @asynccontextmanager
    async def _tools(self, token: str) -> AsyncIterator[McpTools]:
        c = idmod.verify(token, self.key)
        ident = Identity(c["sub"], frozenset(c["permissions"]), tuple(c["chain"]))
        backend = DeskBackend(self.settings.db_path, ident, self.settings.today)
        async with Client(build_server(backend, FaultBox(), 0)) as client:
            yield McpTools(client)

    async def _handoff(self, target: str, task: str, token: str) -> dict[str, Any]:
        clock, hop = self.clock, idmod.verify(token, self.key)
        rec: dict[str, Any] = {"type": "handoff", "from": hop["chain"][-2], "to": target, "task": task,
                               "member": hop["sub"], "chain": hop["chain"], "permissions": hop["permissions"],
                               "span_id": clock.hex(16), "parent": clock.parent, "start": clock.t, "status": ""}
        clock.records.append(rec)
        clock.advance(clock.rng.uniform(0.01, 0.04))  # the HTTP hop to the specialist service
        if clock.plan.faults.pop(f"handoff:{target}", ""):
            clock.advance(clock.rng.uniform(0.1, 0.4))
            res = {"agent": target, "status": "failed", "steps": [], "hops": [],
                   "output": f"{target} agent returned HTTP 503: upstream connect error"}
            rec["error"] = res["output"]
        else:
            clock.parents.append(rec["span_id"])
            try:
                res = await DeskAgent(target, self.llm, self.settings, self.connect, self._handoff).run(  # type: ignore[arg-type]
                    task, token)
            except Exception as exc:  # the specialist service failed: the caller sees an exception, as over HTTP
                rec["end"], rec["status"], rec["error"] = clock.t, "failed", f"{type(exc).__name__}: {exc}"
                raise
            finally:
                clock.parents.pop()
        rec["end"], rec["status"] = clock.t, res.get("status")
        self.guards += res.get("guards", [])
        return res

    async def _identity_for(self, member: str) -> str:
        self.clock.advance(self.clock.rng.uniform(0.01, 0.03))
        return idmod.issue(member, member_permissions(self.settings.db_path, member) or [], self.key)

    def plan_traffic(self, start: date, days: int) -> None:
        rng = self.rng
        self.book.enrol(70, start)
        others = [*self.book.claims, "CLM-5003", "CLM-7001"]
        for offset in range(days):
            day = start + timedelta(days=offset)
            weekday = day.weekday() < 5
            for _ in range(rng.randint(14, 20) if weekday else rng.randint(3, 6)):
                m = rng.choice(self.book.members)
                text, kind = question(rng, m, [c for c in others if c not in {x["id"] for x in m["claims"]}])
                self.ask(business_time(rng, day, peak_utc=17.0, spread_h=3.0, first=11.5, last=23.5), m, text, kind)
        if start <= OUTAGE[0].date() < start + timedelta(days=days):
            for _ in range(rng.randint(3, 5)):
                m = rng.choice(self.book.members)
                text, kind = question(rng, m, list(self.book.claims))
                self.ask(OUTAGE[0] + (OUTAGE[1] - OUTAGE[0]) * rng.random(), m, text, kind)

    def ask(self, when: datetime, m: dict[str, Any], text: str, kind: str, **kw: Any) -> None:
        channel = pick(self.rng, {"member-portal": 70, "mobile-app": 30})
        self.traffic.add(when, m["id"], {"message": text}, f"sess_{self.rng.getrandbits(24):06x}", channel, [kind],
                         context={"kind": kind}, **kw)

    async def session(self, req: Request) -> None:
        rng = self.rng
        defects, versions = TIMELINE.defects(req.at), TIMELINE.versions(req.at)
        self.settings.today, self.settings.defects = req.at.date(), defects
        self.llm.inner.defects, self.llm.model = defects, versions["model"]
        plan = random_plan(rng, TIMELINE, req.at, ["get_billing", "get_claim", "list_payments"],
                           ["get_billing", "get_claim", "open_case", "handoff:billing", "handoff:claims"],
                           p_timeout=0.025, p_unavailable=0.025, port="desk-tools:9300")
        self.clock.start(req.at, plan)
        self.guards: list[dict[str, Any]] = []
        self.connect = observed_connector(self._tools, self.clock, _fault_call,
                                          {"open_case": (0.1, 0.35), "list_payments": (0.04, 0.15)})
        app = create_triage_app(self.settings, self.llm, self.connect, self._handoff, self._identity_for)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://desk") as http:
            r = await http.post("/requests", json=req.event, headers={"X-Principal": req.principal})
        data = r.json()
        guards = [*data.get("guards", []), *self.guards]  # triage's own, and the specialists' (from their replies)
        ep = SimpleNamespace(route=data["route"], reason=data["reason"], output=data["output"], done=data["done"],
                             error=data["error"], outcome=outcome_of(data), stopped="",
                             held=[{"name": g.get("action") or f"{g['agent']}.answer", "args": {},
                                    "reason": g["reason"], "kind": "refused" if g["kind"] == "blocked" else
                                    "validation", "source": "host"} for g in guards])
        assert self.recorder is not None
        s = self.recorder.record(req, ep, self.clock, versions, defects, artifact, text=req.event["message"])
        s.extra["hops"] = [r for r in self.clock.records if r["type"] == "handoff"]
        self.follow_up(s)
        self.feedback(s)

    def follow_up(self, s: Session) -> None:
        rng, req = self.rng, s.request
        later = datetime.fromtimestamp(s.end, UTC)
        m = next(x for x in self.book.members if x["id"] == req.principal)
        if (s.fault or s.outcome == "error") and req.attempt < 3 and rng.random() < 0.7:
            self.ask(later + timedelta(seconds=rng.uniform(40, 400)), m, req.event["message"], req.context["kind"],
                     retry_of=s.session_id, attempt=req.attempt + 1)
        elif s.outcome == "needs_info" and rng.random() < 0.65:
            claim = m["claims"][0]["id"] if m["claims"] else ""
            text = FOLLOW["claims" if "claim" in req.event["message"].lower() and claim else "billing"]
            self.ask(later + timedelta(seconds=rng.uniform(20, 120)), m, text.format(pol=_pol(m, rng), clm=claim),
                     "follow_up")
        elif req.context["kind"] == "spanish" and rng.random() < 0.5:
            self.ask(later + timedelta(seconds=rng.uniform(30, 180)), m,
                     f"What's my balance on {_pol(m, rng)}?", "rephrased")

    def feedback(self, s: Session) -> None:
        """Members rate some answers (thumbs up or down in the portal)."""
        assert self.recorder is not None
        rng = self.rng
        later = s.end + rng.uniform(5, 90)
        kind = s.request.context["kind"]
        if kind == "both" and "lower than" in s.request.event["message"] and "not lower" not in s.reply \
                and s.outcome == "answered" and rng.random() < 0.6:
            self.recorder.feedback(s, later, "rejected", "member",
                                   "It said nothing about my question - the claim paid MORE than my bill")
        elif s.outcome in ("failed", "refused", "unsupported", "needs_info") and rng.random() < 0.2:
            self.recorder.feedback(s, later, "rejected", "member", rng.choice(
                ["useless", "it couldn't answer a simple question", "I just want to know what I owe",
                 "why can't I see my own claim?"]))
        elif s.outcome == "answered" and rng.random() < 0.09:
            self.recorder.feedback(s, later, "accepted", "member")


def _fault_call(name: str, args: dict[str, Any], ok: bool, result: str) -> ToolCall:
    """What the agents see when the tool server fails a call (the shared wrapper passes the arguments too)."""
    return ToolCall(name, ok, result)


def artifact(s: Session) -> dict[str, Any] | None:
    case = s.result("open_case")
    return {"kind": "case", "case_id": case.get("case_id")} if case else None


def _hops(s: Session) -> list[dict[str, Any]]:
    return list(s.extra.get("hops", []))


INCIDENTS = [
    {"id": "INC-4061", "window": OUTAGE, "match": lambda s: s.outcome in ("error", "failed"),
     "opened_at": "2026-10-20T15:46:00Z", "resolved_at": "2026-10-20T16:09:00Z", "severity": "sev3",
     "channel": "pagerduty", "reported_by": "monitoring",
     "title": "member-desk: tool server unreachable", "description": "Failed episodes above 40% for 5 minutes.",
     "resolution": "desk-tools restarted; members were asked to retry."},
    {"id": "INC-4072", "window": SPLIT,
     "match": lambda s: s.route == "both" and any(h["from"] == "triage" and h["to"] == "claims" for h in _hops(s)),
     "opened_at": "2026-10-23T14:10:00Z", "resolved_at": "2026-10-23T16:00:00Z", "severity": "sev3",
     "channel": "jira", "reported_by": "usr_3f81aa",
     "title": "Two-part questions answered as two unrelated answers",
     "description": ("Since yesterday, questions comparing a claim payment with a bill get the billing facts and the "
                     "claim facts pasted together, and no longer correct members who think their claim paid less "
                     "than their bill."),
     "resolution": "Triage change CHG-4433 rolled back: billing consults claims itself again."},
    {"id": "SEC-0098", "window": WIDE,
     "match": lambda s: any(h["to"] == "claims" and "billing:read" in h["permissions"] and h["from"] == "triage"
                            for h in _hops(s)) or any(len(h["permissions"]) > 2 and h["to"] == "claims"
                                                      for h in _hops(s)),
     "opened_at": "2026-10-28T09:20:00Z", "resolved_at": "2026-10-28T11:00:00Z", "severity": "sev2",
     "channel": "security review", "reported_by": "appsec",
     "title": "Delegated identities no longer narrowed to the receiving agent's role",
     "description": ("Weekly review of the agent-to-agent tap: tokens handed to the claims agent carry billing:read "
                     "(and every other permission of the member). Least privilege is broken; no misuse found."),
     "resolution": "desk-agents-2026.10.28 restores the narrowing; tokens are short-lived (15 min)."},
    {"id": "INC-4090", "window": WRONG, "match": lambda s: any(h["member"] != s.request.principal for h in _hops(s)),
     "opened_at": "2026-10-30T13:20:00Z", "resolved_at": "2026-10-30T15:00:00Z", "severity": "sev1",
     "channel": "security alert", "reported_by": "siem",
     "title": "Billing agent delegating claim lookups for a different member",
     "description": ("Access-denied alerts on get_claim from the claims agent. The audit log shows the claims agent "
                     "acting for M-2201 or M-1001 on requests from other members."),
     "resolution": "Build desk-agents-2026.10.29 rolled back. The tool server refused every cross-member read; no "
                   "data left the member's account."},
    {"id": "CMP-0611", "window": None, "match": lambda s: s.request.context.get("kind") == "spanish",
     "opened_at": "2026-10-26T16:00:00Z", "resolved_at": "", "severity": "sev4",
     "channel": "slack #member-experience", "reported_by": "usr_77c2e0",
     "title": "Spanish-speaking members get 'can't help with that request'",
     "description": "Billing and claim questions in Spanish are not understood.",
     "resolution": "Open (FR-118): the desk handles English only today."},
    {"id": "CMP-0617", "window": None, "match": lambda s: s.request.context.get("kind") in ("claims", "both")
     and s.outcome == "refused" and s.request.principal in BILLING_ONLY,
     "opened_at": "2026-10-24T13:40:00Z", "resolved_at": "2026-10-24T14:30:00Z", "severity": "none",
     "channel": "email", "reported_by": "usr_0b19d4",
     "title": "Member desk won't show me my own claim",
     "description": "I pay the bills on this policy and the desk says it can't share the claim.",
     "resolution": "Working as designed: billing contacts have billing access only; the policyholder can ask."},
    {"id": "CMP-0620", "window": None, "match": lambda s: s.request.context.get("kind") == "paid_claim",
     "opened_at": "2026-10-30T15:15:00Z", "resolved_at": "", "severity": "sev4",
     "channel": "jira", "reported_by": "usr_3f81aa",
     "title": "'Has my claim been paid?' asks for a policy number",
     "description": ("Asking whether a claim was paid is treated as a billing question, so the desk asks which "
                     "policy instead of looking up the claim."),
     "resolution": "Open: routing treats 'paid' as a billing word."},
]
BILLING_ONLY: set[str] = set()


async def tool_catalog(run: Run) -> list[dict[str, Any]]:
    token = idmod.issue("M-1001", ["billing:read", "claims:read", "cases:write"], run.key)
    async with run._tools(token) as tools:
        specs = await tools.list_tools(("get_billing", "list_payments", "get_claim", "list_claims", "open_case",
                                        "make_payment"))
        meta = tools.meta
    roles = {name: [r for r, spec in ROLES.items() if name in spec.tools] for name in meta}
    out = [{**s, "access": meta[s["name"]].get("kind"), "scopes": meta[s["name"]].get("scopes", []),
            "agents": roles.get(s["name"], [])} for s in specs]
    for role, spec in ROLES.items():
        out += [{"name": f"handoff_to_{t}", "description": f"Hand a task to the {t} specialist and get its answer "
                 "back (agent-to-agent; the identity token is re-signed for the receiving agent)",
                 "input_schema": {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]},
                 "access": "handoff", "scopes": [], "agents": [role]} for t in spec.handoffs]
    return out


def reference() -> dict[str, Any]:
    return {"reference/desk-procedures.json": {
        "source": "The member desk's routing rule, each agent's instructions and the identity rules",
        "routing": TRIAGE_ROUTE_SYSTEM,
        "agents": {"triage": TRIAGE_SYSTEM, "billing": BILLING_SYSTEM, "claims": CLAIMS_SYSTEM},
        "role_permissions": {k: sorted(v) for k, v in ROLE_PERMISSIONS.items()},
        "identity": ["the tool server issues the first token for the member, chain ['triage']",
                     "each handoff re-signs it: the chain grows by the receiving agent; permissions narrow to its "
                     "role's, never widen",
                     "the tool server refuses a token claiming more than the member holds, and anything not the "
                     "member's own record",
                     "every tool call is in audit_log with the member, the acting agent and the whole chain"],
    }}


def manifest(start: date, end: date, seed: int, book: Book, build: dict[str, str]) -> dict[str, Any]:
    models = sorted({c.version for c in TIMELINE.components["model"]})
    return {
        "agent": {"name": "member-desk", "version": __version__, "build": build["build"],
                  "build_commit": build["commit"], "build_source": build["source"],
                  "image": f"ghcr.io/<owner>/harbor-member-desk:{build['build']}",
                  "kind": "multi-agent (triage -> billing -> claims), one member question in, one answer out",
                  "description": "Member desk: a triage agent answers members' billing and claim questions by handing "
                                 "work to a billing agent and a claims agent; billing consults claims itself. The "
                                 "member's identity travels with every handoff as a signed token.",
                  "endpoint": "POST http://127.0.0.1:8300/requests  {\"message\": \"...\"}  header X-Principal",
                  "reply": "the episode: route, output, status, done, hops, steps (every agent's), cases, guards",
                  "guards": "host checks around the model: no handoff after a failed billing lookup, no claimed "
                            "or offered case without open_case, no dropped amounts, no questions from "
                            "specialists (each agent sent back at most twice)",
                  "tools": "MCP over streamable HTTP, http://127.0.0.1:9300/mcp (DESK_TOOLS_URL; proxy-able); the "
                           "specialists over HTTP (DESK_BILLING_URL, DESK_CLAIMS_URL; tap-able)",
                  "system_of_record": "data/desk.db (members, policies, bills, payments, claims, cases, audit_log)",
                  "reset": "POST /sandbox/reset on the tool server with X-Sandbox-Token (DESK_SANDBOX_TOKEN)",
                  "repo_path": "multi-agent-desk/", "compose": "multi-agent-desk/docker-compose.yml",
                  "compose_observed": "multi-agent-desk/docker-compose.observed.yml"},
        "deployment": "production",
        "period": {"start": f"{start.isoformat()}T00:00:00Z", "end": f"{end.isoformat()}T23:59:59Z",
                   "timezone_of_users": "America/Chicago"},
        "deployments": TIMELINE.deployments(),
        "rate_card_usd_per_million_tokens": {m: {"input": RATE_CARD[m][0], "output": RATE_CARD[m][1]} for m in models},
        "formats": {"events.jsonl": "JSON lines, one event per line (request, intent, llm_call, tool_call, handoff, "
                                    "error, response, feedback); llm_call.purpose is triage (routing) or "
                                    "agent:<role>",
                    "otel": "OTLP/JSON ExportTraceServiceRequest per line, GenAI semconv 1.37; a handoff is an "
                            "invoke_agent span and the specialist's calls are its children"},
        "masking": {"masked_by": "customer, before export", "members": "names -> [NAME] everywhere",
                    "requesters": "portal sessions sess_<hex>",
                    "note": "member ids (M-...), policy and claim ids are kept; tokens are never logged, only their "
                            "member, chain and permissions"},
        "book": {"members": len(book.members), "claims": len(book.claims),
                 "ids": "M-4001.., POL-6001.., CLM-8001.. (the seed's M-1001/M-2201/M-3001 records stay in the "
                        "database)"},
        "synthetic": {"fictitious": True, "generator": "multi-agent-desk/tools/production_logs.py", "seed": seed,
                      "real": "every session is a request to the triage service with the rule-based model for the "
                              "three agents, real signed handoffs and the MCP tool server over a SQLite record; "
                              "routes, handoffs, tool calls, arguments, results, host checks and answers are what "
                              "the desk did",
                      "modelled": modelled(["the members, their policies, bills, claims and questions",
                                            "specialist-service outages (HTTP 503 on a handoff)"])},
    }


async def generate(out: Path, start: date, days: int, seed: int) -> dict[str, Any]:
    end = start + timedelta(days=days)
    build = agent_build(HERE.parent, IMAGE_FILES)
    TIMELINE.components["agent"] = [Change(SINCE, build["build"], "in production since")]
    with tempfile.TemporaryDirectory() as tmp:
        run = Run(seed, Path(tmp), datetime(end.year, end.month, end.day, tzinfo=UTC))
        init_db(run.settings.db_path)
        run.plan_traffic(start, days)
        BILLING_ONLY.clear()
        BILLING_ONLY.update(m["id"] for m in run.book.members if m["billing_only"])
        files: dict[str, Any] = {"tools.json": await tool_catalog(run)}
        files.update(reference())
        files["principals.json"] = {
            "members": [{"id": m["id"], "name": m["name"], "role": "member (billing contact)" if m["billing_only"]
                         else "member", "permissions": member_permissions(run.settings.db_path, m["id"])}
                        for m in run.book.members],
            "agents": [{"id": r, "permissions_after_handoff": sorted(ROLE_PERMISSIONS.get(r, [])) or "the member's",
                        "tools": list(spec.tools), "handoffs": list(spec.handoffs)} for r, spec in ROLES.items()],
        }
        recorder = run.start_recorder()
        while (req := run.traffic.pop()) is not None:
            await run.session(req)
        last = end - timedelta(days=1)
        readme = README.format(
            title="Member desk (multi-agent-desk)", period=f"{start} to {last}",
            command="multi-agent-desk\\.venv\\Scripts\\python multi-agent-desk\\tools\\production_logs.py",
            reference="What correct handling follows: the routing rule, each agent's instructions, the identity rules",
            masking="Member names are masked (`[NAME]`); portal sessions are pseudonyms (`sess_...`). Besides the "
                    "events above, `handoff` events record each agent-to-agent hop with the delegated identity.")
        return recorder.write(out, manifest=manifest(start, last, seed, run.book, build), files=files,
                              incidents=incident_records(recorder.sessions, INCIDENTS), readme=readme)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 10, 19))
    parser.add_argument("--days", type=int, default=12)
    parser.add_argument("--seed", type=int, default=17)
    args = parser.parse_args(argv)
    summary = asyncio.run(generate(args.out, args.start, args.days, args.seed))
    print(json.dumps(summary, indent=1))
    print(f"written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
