"""Phase 3: suspects for an issue, the enricher (rule-based model), the MCP query server."""

from __future__ import annotations

import json
from typing import Any

import pytest
from conftest import CORE, GITHUB_SPEC, KEY, SAVE, raw_issue
from fastapi.testclient import TestClient
from mcp import Client

from repo_tracker.enrich import ChangeSummary, Enricher, IssueAnalysis
from repo_tracker.enrich.policy import RulesLLM, factory
from repo_tracker.enrich.schemas import Suspect, SuspectCommit
from repo_tracker.graph import GraphQuery
from repo_tracker.graph.suspects import data_file, mentioned_versions, rank, stem, words
from repo_tracker.mcp_server import build_server, http_app
from repo_tracker.sync import Tracker, diff_issue


def issue(number: int, title: str, body: str = "", **extra: Any) -> dict[str, Any]:
    return raw_issue(number, title=title, labels=("bug",)) | {"body": body, **extra}


# ---------------------------------------------------------------------- suspects
def test_words_and_versions():
    assert words("addMonths add_months HTTPServer the reminders") == ["add", "month", "add", "month", "http",
                                                                       "server", "reminder"]
    assert stem("installations") == "install" and stem("policies") == "policy" and stem("tax") == "tax"
    assert mentioned_versions("broken since v1.2.0, fine in 1.1") == ["1.2.0", "1.1"]


def test_rank_scores_and_reasons():
    symbols = [
        {"id": "a.py::save_policy", "kind": "function", "name": "save_policy", "qualname": "save_policy",
         "path": "a.py", "line_start": 1, "line_end": 3},
        {"id": "b.py::load", "kind": "function", "name": "load", "qualname": "load", "path": "billing/b.py",
         "line_start": 1, "line_end": 3},
        {"id": "c.py::other", "kind": "function", "name": "other", "qualname": "other", "path": "c.py",
         "line_start": 1, "line_end": 3},
        {"id": "tests/test_a.py::test_save", "kind": "test", "name": "test_save", "qualname": "test_save",
         "path": "tests/test_a.py", "line_start": 1, "line_end": 2},
    ]
    found = rank({"title": "Saving a policy fails", "body": "see save_policy in a.py; billing"}, symbols,
                 {"a.py::save_policy": [{"sha": "s1"}]}, {"a.py::save_policy": {"c.py::other"}})
    assert [s["id"] for s in found] == ["a.py::save_policy", "c.py::other", "b.py::load"]
    top = found[0]
    assert top["recent_commits"] == ["s1"] and any(r.startswith("named in the issue") for r in top["reasons"])
    assert any(r.startswith("file named") for r in top["reasons"]) and "changed recently (1 commit(s))" in top["reasons"]
    assert found[1]["reasons"] == ["calls or is called by a match"]
    # tests only compete when the issue is about a test
    assert "tests/test_a.py::test_save" in [s["id"] for s in rank({"title": "test_save fails alone"}, symbols, {}, {})]


def test_data_file_candidate():
    f = data_file("config/billing.yaml", "currency: USD\ngrace:\n  lapse_days: 5\nstate: PA\n",
                  {"title": "Policy lapsed", "body": "lapse after five days in PA"})
    assert f["kind"] == "file" and f["line_start"] == 3 and f["line_end"] == 3 and "lapse" in f["content"]
    blank = data_file("x.json", "{}", {"title": "nothing"})
    assert (blank["line_start"], blank["line_end"], blank["line_score"]) == (1, 1, 0)


def test_suspects_for_an_issue(world, github, settings, store, graph, upstream, transport):
    tracker, q = world
    github.issues = [
        issue(20, "Saving is broken", "The save in core.py returns the wrong value since widgets 1.0."),
        issue(21, "Load drops data", "load() loses rows", created_at="2026-10-01T00:00:00Z"),
        issue(22, "Nothing matches", "zzz qqq"),
    ]
    upstream.git("tag", "widgets-1.0", "v1")
    upstream.commit("Settings", {"config/limits.yaml": "max_rows: 10\nretry: 3\n"})
    upstream.publish()
    tracker.sync(GITHUB_SPEC)

    found = q.suspects(KEY, 20)
    assert found["why_this_revision"] == "tag widgets-1.0 named in the issue" and found["rev"] == 1
    assert found["suspects"][0]["id"] == SAVE
    assert found["window_from"] is None                       # nothing before v1: the window is the whole history
    # opened before the first commit: the earliest revision is the latest before it, else the tip
    assert q.suspects(KEY, 21)["why_this_revision"] in ("the tip", "the default branch when the issue was opened")
    assert q.suspects(KEY, 22)["suspects"] == []
    at_tip = q.suspects(KEY, 20, at="main", limit=3)
    assert at_tip["why_this_revision"] == "asked for main" and len(at_tip["suspects"]) <= 3
    assert any(c["sha"] for c in at_tip["commits"])          # save changed in the window
    github.issues.append(issue(23, "Row limit too low", "max rows retry limits"))
    tracker.sync(GITHUB_SPEC)
    top = q.suspects(KEY, 23)["suspects"][0]
    assert top["id"] == "config/limits.yaml" and top["kind"] == "file" and top["line_start"] == 1
    with pytest.raises(Exception, match="no issue"):
        q.suspects(KEY, 999)


def test_source_and_read_file(world):
    _, q = world
    src = q.source(KEY, SAVE)
    assert src["text"].startswith("def save(x):") and src["line_start"] == 1
    assert q.source(KEY, SAVE, at="v1")["text"] == "def save(x):\n    return helper(x)"
    part = q.read_file(KEY, CORE, start=5, end=6)
    assert part["text"] == "def helper(x):\n    return x" and part["lines"] == 11
    assert q.read_file(KEY, CORE, start=0)["start"] == 1
    with pytest.raises(Exception, match="no file"):
        q.read_file(KEY, "nope.py")
    assert [i["number"] for i in q.issues(KEY)] == [7]
    assert q.issues(KEY, state="open") == [] and q.issues(KEY, defect=False) == []


def test_descriptions_are_kept_and_diffed_compactly():
    before = {"number": 1, "title": "t", "body": "old", "state": "open", "labels": [], "defect": True,
              "created_at": "2026-11-01T00:00:00Z", "updated_at": "2026-11-01T00:00:00Z"}
    after = before | {"body": "new and longer", "updated_at": "2026-11-02T00:00:00Z"}
    assert diff_issue("r", before, after)[0].payload["changes"] == {"body": {"changed": True}}
    assert diff_issue("r", before | {"body": None}, before | {"body": ""}) == []


# ---------------------------------------------------------------------- the enricher
class Bogus(RulesLLM):
    """Names a suspect it was never shown, and a commit that does not exist."""

    async def structured(self, *, system: str, user: str, schema: type, effort: str = "medium") -> Any:
        answer = await super().structured(system=system, user=user, schema=schema, effort=effort)
        if schema is IssueAnalysis:
            answer.suspects.insert(0, Suspect(symbol="made/up.py::nothing", reason="guess"))
            answer.suspect_commits.append(SuspectCommit(sha="f" * 40, reason="guess"))
        return answer


class Broken(RulesLLM):
    async def structured(self, **kwargs: Any) -> Any:
        raise TimeoutError("model unreachable")


def test_enricher_writes_analyses(world, settings, store, graph, github, upstream, transport):
    _, q = world
    settings.enrich_kinds = frozenset({"commits", "pulls", "issues"})
    github.issues.append(issue(20, "Saving is broken", "save in core.py"))
    enricher = Enricher(settings, store, graph, Bogus())
    tracker = Tracker(settings, store, transport, graph)
    tracker.sync(GITHUB_SPEC)       # fetch issue 20 (graph only; enricher not wired into this tracker)
    import asyncio

    counts = asyncio.run(enricher.run(GITHUB_SPEC, tracker.mirror(GITHUB_SPEC)))
    assert counts == {"commits": 4, "pulls": 1, "issues": 2}
    head = q.commit(KEY, upstream.head())["analysis"]
    assert head["kind"] == "feature" and head["_by"]["model"] == "repo-tracker-rules"
    assert q.commit(KEY, upstream.head("HEAD~1"))["analysis"] is not None      # the merge, on main
    assert q.pull(KEY, 3)["analysis"]["summary"].startswith("Faster save")
    a = q.issue(KEY, 20)["analysis"]
    assert a["classification"] == "code_bug" and a["suspects"][0]["symbol"] == SAVE
    assert a["dropped"] == 1 and all(s["symbol"] != "made/up.py::nothing" for s in a["suspects"])
    assert a["suspects"][0]["path"] == CORE and a["suspects"][0]["lines"] == [1, 2]   # as of when it was opened
    assert all(c["sha"] != "f" * 40 for c in a["suspect_commits"])
    # the cursor moved: nothing new, nothing done
    assert asyncio.run(enricher.run(GITHUB_SPEC, tracker.mirror(GITHUB_SPEC))) == {"commits": 0, "pulls": 0,
                                                                                    "issues": 0}


def test_enricher_limits_and_failures(world, settings, store, graph, monkeypatch, transport):
    import asyncio

    tracker, _ = world
    settings.enrich_kinds = frozenset({"commits"})
    settings.enrich_max = 2
    graph.run("DELETE FROM graph_cursors WHERE name = 'enrich'")
    enricher = Enricher(settings, store, graph, RulesLLM())
    mirror = tracker.mirror(GITHUB_SPEC)
    assert asyncio.run(enricher.run(GITHUB_SPEC, mirror))["commits"] == 2
    assert asyncio.run(enricher.run(GITHUB_SPEC, mirror))["commits"] == 2     # the rest, next time
    assert asyncio.run(enricher.run(GITHUB_SPEC, mirror))["commits"] == 0
    graph.run("DELETE FROM graph_cursors WHERE name = 'enrich'")
    with pytest.raises(TimeoutError):
        asyncio.run(Enricher(settings, store, graph, Broken()).run(GITHUB_SPEC, mirror))
    assert graph.cursor(KEY, "enrich") is None or int(graph.cursor(KEY, "enrich")) < store.last_seq()

    # wired into the tracker: the model comes from harbor_llm, a failure is reported, not raised
    settings.enrich_enabled = True
    monkeypatch.setenv("TRACKER_LLM_PROVIDER", "SCRIPTED")
    monkeypatch.setenv("LLM_SCRIPT", "repo_tracker.enrich.policy:factory")
    report = Tracker(settings, store, transport, graph).sync(GITHUB_SPEC)
    assert report.errors == [] and report.enriched == {"commits": 2, "pulls": 0, "issues": 0}
    assert "enriched" in report.as_dict()
    broken = Tracker(settings, store, transport, graph, llm=Broken())
    graph.run("DELETE FROM graph_cursors WHERE name = 'enrich'")
    assert broken.sync(GITHUB_SPEC).errors == ["enrich: TimeoutError: model unreachable"]


async def test_rules_model():
    llm = factory({})
    ctx = "Context:\n" + json.dumps({"commit": {"subject": "Fix the rounding"}, "files": [{"path": "a/x.py"}]})
    s = await llm.structured(system="", user=ctx, schema=ChangeSummary)
    assert (s.kind, s.risk, s.areas) == ("fix", "medium", ["a"])
    docs = await llm.structured(system="", user="Context:\n" + json.dumps(
        {"pull_request": {"title": "Update README"}, "files": ["README.md"]}), schema=ChangeSummary)
    assert (docs.kind, docs.risk) == ("docs", "low")
    big = await llm.structured(system="", user="Context:\n" + json.dumps(
        {"commit": {"subject": "Add things"}, "files": [f"src/f{i}.py" for i in range(11)]}), schema=ChangeSummary)
    assert (big.kind, big.risk) == ("feature", "high")
    empty = await llm.structured(system="", user="Context:\n" + json.dumps({"issue": {"title": "?"}}),
                                 schema=IssueAnalysis)
    assert empty.classification == "needs_info" and empty.suspects == [] and empty.missing_information
    with pytest.raises(ValueError):
        await llm.structured(system="", user="Context:\n{}", schema=dict)
    with pytest.raises(NotImplementedError):
        await llm.create(messages=[])


# ---------------------------------------------------------------------- the MCP server
def _data(result: Any) -> Any:
    assert not result.is_error, result.content
    if result.structured_content is not None:
        content = result.structured_content
        return content.get("result", content) if set(content) == {"result"} else content
    return json.loads(result.content[0].text)


async def test_mcp_tools(world, settings, store, graph, upstream):
    settings.repos = [GITHUB_SPEC]
    server = build_server(settings, store, graph)
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert sorted(tools) == sorted([
            "list_repos", "graph_stats", "find_symbol", "get_symbol", "get_source", "read_file", "callers_of",
            "callees_of", "tests_for", "get_file", "history_of", "what_changed_between", "get_commit",
            "get_pull_request", "list_issues", "get_issue", "suspects_for_issue", "get_release", "recent_events",
            "search_code"])
        assert all(t.meta == {"kind": "read", "scopes": ["graph:read"]} and t.annotations.read_only_hint
                   for t in tools.values())

        async def call(name: str, **args: Any) -> Any:
            return _data(await client.call_tool(name, args))

        assert (await call("list_repos"))[0]["default_branch"] == "main"
        assert (await call("graph_stats", at="v1"))["rev"] == 1
        assert [s["id"] for s in await call("find_symbol", query="save")] == [SAVE]
        assert (await call("get_symbol", symbol_id=SAVE))["owners"] == ["@core"]
        assert (await call("get_source", symbol_id=SAVE))["text"].startswith("def save")
        assert (await call("read_file", path=CORE, start=1, end=1))["text"] == "def save(x):"
        assert len((await call("callers_of", symbol_id=SAVE))["callers"]) == 2
        assert (await call("callees_of", symbol_id=SAVE))["callees"][0]["name"] == "helper"
        assert (await call("tests_for", symbol_id=SAVE))["tests"]
        assert (await call("get_file", path=CORE))["lang"] == "python"
        assert (await call("history_of", symbol_id=SAVE))[0]["change"] == "modified"
        assert (await call("history_of", path=CORE))
        assert (await call("what_changed_between", start="v1", end="v2"))["pulls"] == [3]
        assert (await call("get_commit", sha="v2"))["sha"] == upstream.head()
        assert (await call("get_pull_request", number=3))["number"] == 3
        assert (await call("list_issues", defects_only=True))[0]["number"] == 7
        assert (await call("get_issue", number=7))["defect"] is True
        assert "suspects" in await call("suspects_for_issue", number=7)
        assert (await call("get_release", tag="v2"))["previous"] == "v1"
        page = await call("recent_events", kind="pr.*", limit=5)
        assert page["events"][0]["kind"] == "pr.opened" and page["last_seq"] >= 1
        assert (await call("recent_events", after=10**6))["events"] == []

        for name, args, message in [("get_symbol", {"symbol_id": "nope"}, "no symbol"),
                                    ("graph_stats", {"repo": "git:other"}, "not tracked"),
                                    ("history_of", {}, "pass path or symbol_id")]:
            result = await client.call_tool(name, args)
            assert result.is_error and message in result.content[0].text

    settings.repos = [GITHUB_SPEC, GITHUB_SPEC.__class__("git", "x", "/x")]
    async with Client(build_server(settings, store, graph)) as client:
        result = await client.call_tool("graph_stats", {})
        assert result.is_error and "several repositories" in result.content[0].text


async def test_mcp_search_code(world, settings, store, graph, db, monkeypatch):
    from repo_tracker.vectors import EmbedError, HashEmbedder, VectorIndex

    settings.repos = [GITHUB_SPEC]
    tracker, _ = world
    vectors = VectorIndex(db, HashEmbedder(64))
    vectors.refresh(KEY, tracker.mirror(GITHUB_SPEC))
    async with Client(build_server(settings, store, graph, vectors)) as client:
        async def call(**args: Any) -> Any:
            return _data(await client.call_tool("search_code", args))

        found = await call(query="def load save", kinds=["symbol"], limit=2)
        assert found["model"] == "hash-64" and found["hits"][0]["key"] == "pkg/load.py::load"
        assert len(found["hits"]) == 2 and all(h["kind"] == "symbol" for h in found["hits"])
        assert (await call(query="bug", repo=KEY, kinds=["issue"]))["hits"][0]["key"] == "7"
        assert len((await call(query="save"))["hits"]) == 10
        for args, message in [({"query": "x", "repo": "git:other"}, "not tracked"),
                              ({"query": "x", "kinds": ["nope"]}, "")]:
            result = await client.call_tool("search_code", args)
            assert result.is_error and message in result.content[0].text

        def broken(self, texts):
            raise EmbedError("the model is down")
        monkeypatch.setattr(HashEmbedder, "embed", broken)
        result = await client.call_tool("search_code", {"query": "x"})
        assert result.is_error and "the model is down" in result.content[0].text
    async with Client(build_server(settings, store, graph)) as client:
        result = await client.call_tool("search_code", {"query": "x"})
        assert result.is_error and "vector index is off" in result.content[0].text


def test_mcp_over_http_needs_the_token(world, settings, store, graph):
    settings.repos = [GITHUB_SPEC]
    settings.mcp_token = ""
    with TestClient(http_app(settings, store, graph), base_url="http://127.0.0.1:9950") as client:
        assert client.post("/mcp", json={}).status_code == 403
    settings.mcp_token = "mcptok"
    with TestClient(http_app(settings, store, graph), base_url="http://127.0.0.1:9950") as client:
        assert client.post("/mcp", json={}).status_code == 401
        assert client.post("/mcp", json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "t", "version": "1"}}}
        ok = client.post("/mcp", json=init, headers={"Authorization": "Bearer mcptok",
                                                     "Accept": "application/json, text/event-stream"})
        assert ok.status_code == 200 and "repo-graph" in ok.text


# ---------------------------------------------------------------------- HTTP and command line
def test_endpoints_and_commands(world, settings, monkeypatch, capsys):
    from repo_tracker.__main__ import main
    from repo_tracker.service import create_app

    with TestClient(create_app(settings)) as client:
        assert "suspects" in client.get("/graph/suspects", params={"number": 7}).json()
        assert client.get("/graph/source", params={"id": SAVE}).json()["text"].startswith("def save")

    monkeypatch.setenv("TRACKER_REPOS", "acme/widgets")
    monkeypatch.setenv("TRACKER_DATA", str(settings.data_dir))
    monkeypatch.setenv("TRACKER_ENRICH", "0")
    assert main(["graph", "suspects", "7"]) == 0
    assert json.loads(capsys.readouterr().out)["issue"] == 7
    assert main(["graph", "source", SAVE]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "save"
    assert main(["enrich"]) == 2
    assert "TRACKER_ENRICH=1" in capsys.readouterr().err
    monkeypatch.setenv("TRACKER_ENRICH", "1")
    monkeypatch.setenv("TRACKER_ENRICH_KINDS", "pulls")
    monkeypatch.setenv("TRACKER_LLM_PROVIDER", "SCRIPTED")
    monkeypatch.setenv("LLM_SCRIPT", "repo_tracker.enrich.policy:factory")
    assert main(["enrich", "--repo", KEY]) == 0
    assert json.loads(capsys.readouterr().out) == {"repo": KEY, "enriched": {"commits": 0, "pulls": 1, "issues": 0}}


def test_patch(world, upstream):
    tracker, _ = world
    mirror = tracker.mirror(GITHUB_SPEC)
    assert "+    return helper(x) or x" in mirror.patch(upstream.head("feature/fast-save"))
    assert GraphQuery  # imported for type users
