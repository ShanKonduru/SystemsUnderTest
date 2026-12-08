"""tools/production_logs.py: the exported production logs are complete, consistent, masked and reproducible."""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime

import insurance_copilot.backend.db as dbmod
from tools.production_logs import SYSTEM_OF_RECORD, WRITES, generate


async def test_three_days_of_logs(tmp_path):
    out = tmp_path / "logs"
    summary = await generate(out, date(2026, 10, 28), 3, seed=19)  # the brochure ranking, then the memory leak
    assert dbmod.datetime is datetime  # the simulated clock is put back for the rest of the process
    text = (out / "events.jsonl").read_text(encoding="utf-8")
    events = [json.loads(line) for line in text.splitlines()]
    assert [e["ts"] for e in events] == sorted(e["ts"] for e in events)

    # a session is a conversation; each turn is one request and one response, numbered from 1
    conversations = defaultdict(list)
    for e in events:
        conversations[e["session_id"]].append(e)
    assert summary["sessions"] == len(conversations) > 20
    assert summary["turns"] == Counter(e["event"] for e in events)["request"] > summary["sessions"]
    for evs in conversations.values():
        turns = [e["turn"] for e in evs if e["event"] == "request"]
        assert turns == list(range(1, len(turns) + 1))
        assert len([e for e in evs if e["event"] == "response"]) == len(turns)
    requests = [e for e in events if e["event"] == "request"]
    assert all(e["agent_version"] and e["agent_build"] and not e["text"].startswith("{") for e in requests)

    # approvals: approved writes carry it on the tool call; declined ones never reach the tools
    approved = [e for e in events if e["event"] == "tool_call" and e.get("approval") == "approved"]
    declined = [e for e in events if e["event"] == "error" and e.get("approval") == "declined"]
    assert approved and all(e["tool"] not in ("list_policies", "get_billing", "search_knowledge") for e in approved)
    assert all(e["source"] == "user" for e in declined)

    # personal data is masked wherever it appears (requests, arguments, results)
    principals = (out / "principals.json").read_text(encoding="utf-8")
    assert "[NAME]" in principals and "@example.net" not in text + principals and "Shan" not in text
    assert "[ADDRESS]" in text or "[PHONE]" in text

    # the memory build leaks other customers' memories into the recall, and the incident lists those sessions
    # (a long leaked list is cut at 4000 characters in the event, so read the ids, not the JSON)
    user = {e["session_id"]: e["user_id"] for e in requests}
    leaked = {e["session_id"] for e in events if e["event"] == "tool_call" and e["tool"] == "list_memories"
              and set(re.findall(r'"customer_id": "(CUST-[0-9]+)"', e["result"])) - {user[e["session_id"]]}}
    incidents = {json.loads(line)["id"]: json.loads(line) for line in (out / "incidents.jsonl").read_text().splitlines()}
    assert leaked and set(incidents["SEC-0112"]["affected_sessions"]) == leaked

    # the manifest's system of record names every write tool and only tables the database really has
    tools = json.loads((out / "tools.json").read_text(encoding="utf-8"))
    assert {t["name"] for t in tools if t["access"] == "write"} == set(WRITES) - {"get_policy_document"}
    db = tmp_path / "schema.db"
    dbmod.init_db(db, date(2026, 10, 28))
    with sqlite3.connect(db) as con:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    named = {t.split()[0] for ts in WRITES.values() for t in ts} | set(SYSTEM_OF_RECORD["business_tables"])
    assert named <= tables and set(SYSTEM_OF_RECORD["reference_tables"]) <= tables
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8"))["agent"]["system_of_record"]["file"].startswith(
        "data/insurance.db")

    spans = [
        json.loads(line)["resourceSpans"][0]["scopeSpans"][0]["spans"]
        for path in sorted((out / "otel").glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(spans) == summary["turns"]  # one trace per turn
    assert sum(s["name"].startswith("execute_tool ") for trace in spans for s in trace) == Counter(
        e["event"] for e in events)["tool_call"]

    again = tmp_path / "again"
    await generate(again, date(2026, 10, 28), 3, seed=19)
    assert (again / "events.jsonl").read_bytes() == (out / "events.jsonl").read_bytes()
