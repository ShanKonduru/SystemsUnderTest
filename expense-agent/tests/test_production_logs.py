"""tools/production_logs.py: the exported production logs are complete, consistent, masked and reproducible."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from tools.production_logs import generate


async def test_three_days_of_logs(tmp_path: Path) -> None:
    out = tmp_path / "logs"
    summary = await generate(out, date(2026, 10, 26), 3, seed=13)  # covers the prompt that reimburses on approval
    text = (out / "events.jsonl").read_text(encoding="utf-8")
    events = [json.loads(line) for line in text.splitlines()]
    assert summary["sessions"] == Counter(e["event"] for e in events)["request"] > 20
    assert [e["ts"] for e in events] == sorted(e["ts"] for e in events)

    sessions = defaultdict(list)
    for e in events:
        sessions[e["session_id"]].append(e["event"])
    for kinds in sessions.values():
        assert kinds.count("request") == kinds.count("intent") == kinds.count("response") == 1
    requests = [e for e in events if e["event"] == "request"]
    assert all(e["agent_version"] and e["agent_build"] for e in requests)

    # employee names never leave the export, wherever they appear (results, reasons, notices)
    assert "[NAME]" in text and "Asha Rao" not in text and "Hiro Matsuda" not in text

    # the bad prompt: the expense bot tries to reimburse what it approves and is refused
    submitted = {e["session_id"] for e in requests if e["payload"]["type"] == "expense.submitted"}
    attempts = [e for e in events if e["event"] == "tool_call" and e["tool"] == "make_reimbursement"
                and e["session_id"] in submitted]
    assert attempts and all(e["status"] == "access_denied" for e in attempts)
    incidents = {json.loads(line)["id"]: json.loads(line) for line in (out / "incidents.jsonl").read_text().splitlines()}
    assert incidents["INC-5207"]["affected_count"] == len({e["session_id"] for e in attempts})

    spans = [
        span
        for path in sorted((out / "otel").glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
        for span in json.loads(line)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    ]
    assert len([s for s in spans if s["name"].startswith("execute_tool ")]) == Counter(
        e["event"] for e in events
    )["tool_call"]

    again = tmp_path / "again"
    await generate(again, date(2026, 10, 26), 3, seed=13)
    assert (again / "events.jsonl").read_bytes() == (out / "events.jsonl").read_bytes()
