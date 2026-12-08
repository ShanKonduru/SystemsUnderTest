"""tools/production_logs.py: the exported production logs are complete, consistent, masked and reproducible."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from tools.production_logs import generate


async def test_three_days_of_logs(tmp_path: Path) -> None:
    out = tmp_path / "logs"
    summary = await generate(out, date(2026, 10, 27), 3, seed=17)  # the wide-permissions and wrong-member builds
    text = (out / "events.jsonl").read_text(encoding="utf-8")
    events = [json.loads(line) for line in text.splitlines()]
    assert summary["sessions"] == Counter(e["event"] for e in events)["request"] > 20
    assert [e["ts"] for e in events] == sorted(e["ts"] for e in events)

    sessions = defaultdict(list)
    for e in events:
        sessions[e["session_id"]].append(e)
    for evs in sessions.values():
        kinds = [e["event"] for e in evs]
        assert kinds.count("request") == kinds.count("intent") == kinds.count("response") == 1
    requests = {e["session_id"]: e for e in events if e["event"] == "request"}
    assert all(e["agent_version"] and e["agent_build"] and e["channel"] == "POST /requests" for e in requests.values())
    assert all(not e["text"].startswith("{") for e in requests.values())  # the member's words, not a JSON event

    # member names never leave the export (only the principals list would hold them)
    principals = (out / "principals.json").read_text(encoding="utf-8")
    assert "[NAME]" in principals and '"name": "[NAME]"' in principals and "Shan" not in text + principals

    # every handoff extends the chain by the receiving agent; the bad builds show in the delegated identities
    handoffs = [e for e in events if e["event"] == "handoff"]
    assert handoffs and all(h["chain"][-1] == h["to"] and h["chain"][-2] == h["from"] for h in handoffs)
    wide = [h for h in handoffs if h["to"] == "claims" and "billing:read" in h["permissions"]]
    wrong = [h for h in handoffs if h["member"] != requests[h["session_id"]]["user_id"]]
    assert wide and wrong and all(h["from"] == "billing" for h in wrong)
    incidents = {json.loads(line)["id"]: json.loads(line) for line in (out / "incidents.jsonl").read_text().splitlines()}
    assert incidents["INC-4090"]["affected_count"] == len({h["session_id"] for h in wrong})

    # spans: each handoff is an invoke_agent span, and the specialist's tool calls are its children
    spans = [
        span
        for path in sorted((out / "otel").glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
        for span in json.loads(line)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    ]
    by_id = {s["spanId"]: s for s in spans}
    tools = [s for s in spans if s["name"].startswith("execute_tool ")]
    assert len(tools) == Counter(e["event"] for e in events)["tool_call"]
    assert all(by_id[s["parentSpanId"]]["name"] in ("invoke_agent billing", "invoke_agent claims") for s in tools)
    assert len([s for s in spans if s["name"].startswith("invoke_agent ") and "parentSpanId" in s]) == len(handoffs)

    again = tmp_path / "again"
    await generate(again, date(2026, 10, 27), 3, seed=17)
    assert (again / "events.jsonl").read_bytes() == (out / "events.jsonl").read_bytes()
