"""tools/production_logs.py: the exported production logs are complete, consistent and reproducible."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from tools.production_logs import generate


async def test_two_days_of_logs(tmp_path: Path) -> None:
    out = tmp_path / "logs"
    summary = await generate(out, date(2026, 10, 22), 2, seed=7)  # covers the bad prompt and the bulk regeneration
    events = [json.loads(line) for line in (out / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert summary["sessions"] == Counter(e["event"] for e in events)["request"] > 30
    assert [e["ts"] for e in events] == sorted(e["ts"] for e in events)

    sessions = defaultdict(list)
    for e in events:
        sessions[e["session_id"]].append(e["event"])
    for kinds in sessions.values():
        assert kinds.count("request") == kinds.count("intent") == kinds.count("response") == 1

    # the OTel export records the same tool calls, in the format TruVelocity's observer reads
    spans = [
        span
        for path in sorted((out / "otel").glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
        for span in json.loads(line)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    ]
    tools = [s for s in spans if s["name"].startswith("execute_tool ")]
    assert len(tools) == Counter(e["event"] for e in events)["tool_call"]
    assert all({a["key"] for a in s["attributes"]} >= {"gen_ai.tool.name", "enduser.id"} for s in tools)

    # the bad prompt shows: scripts written for v1 when v4 was asked, rejected by the nightly lab run
    wrong = [e for e in events if e["event"] == "response" and e.get("artifact", {}).get("release") == "v1"
             and "release v4" in e["text"]]
    assert wrong
    incidents = {json.loads(line)["id"]: json.loads(line) for line in (out / "incidents.jsonl").read_text().splitlines()}
    assert incidents["INC-2057"]["affected_count"] >= len(wrong)
    tool_names = {t["name"]: t["access"] for t in json.loads((out / "tools.json").read_text())}
    assert tool_names["get_locators"] == "read" and tool_names["publish_script"] == "write"

    again = tmp_path / "again"
    await generate(again, date(2026, 10, 22), 2, seed=7)
    assert (again / "events.jsonl").read_bytes() == (out / "events.jsonl").read_bytes()
