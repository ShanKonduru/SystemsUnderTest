"""Command line.

python -m repo_tracker serve [--host 127.0.0.1] [--port 8950]   the service (polls every TRACKER_POLL_SECONDS)
python -m repo_tracker sync [--repo KEY]                          sync once (and build the graph); exit 1 on errors
python -m repo_tracker events [--after N] [--repo KEY] [--kind K] [--limit N]   print the log as JSON lines
python -m repo_tracker repos                                      the tracked repositories and their last sync

python -m repo_tracker graph build [--repo KEY]                   build the graph from the log and mirrors (no fetch)
python -m repo_tracker graph stats|find|symbol|source|callers|callees|tests|file|changes|commit|pull|issue|
                             suspects|release ...                 ask the graph; prints JSON (see --help of each)
python -m repo_tracker enrich [--repo KEY]                        run the enricher (LLM) on what is new, no fetch
python -m repo_tracker mcp [--http] [--port 9950]                 the MCP query server (stdio, or HTTP + token)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from harbor_agents.lock import single_writer

from repo_tracker.config import Settings
from repo_tracker.graph import GraphBuilder, GraphQuery, GraphStore, NotFound
from repo_tracker.repos import RepoSpec
from repo_tracker.store import Store
from repo_tracker.sync import Tracker

QUESTIONS: dict[str, tuple[list[str], Any]] = {
    # name: (arguments, how to ask)
    "stats": ([], lambda q, r, a: q.stats(r, a.at)),
    "find": (["q"], lambda q, r, a: q.find(r, a.q, a.at, a.kind, a.limit)),
    "symbol": (["id"], lambda q, r, a: q.symbol(r, a.id, a.at)),
    "source": (["id"], lambda q, r, a: q.source(r, a.id, a.at)),
    "callers": (["id"], lambda q, r, a: q.callers(r, a.id, a.at)),
    "callees": (["id"], lambda q, r, a: q.callees(r, a.id, a.at)),
    "tests": (["id"], lambda q, r, a: q.tests_for(r, a.id, a.at)),
    "file": (["path"], lambda q, r, a: q.file(r, a.path, a.at)),
    "changes": (["start", "end"], lambda q, r, a: q.changes(r, a.start, a.end)),
    "commit": (["sha"], lambda q, r, a: q.commit(r, a.sha)),
    "pull": (["number"], lambda q, r, a: q.pull(r, int(a.number))),
    "issue": (["number"], lambda q, r, a: q.issue(r, int(a.number))),
    "suspects": (["number"], lambda q, r, a: q.suspects(r, int(a.number), a.at)),
    "release": (["tag"], lambda q, r, a: q.release(r, a.tag)),
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m repo_tracker")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8950)
    once = sub.add_parser("sync", help="sync once")
    once.add_argument("--repo", help="only this repository key")
    log = sub.add_parser("events", help="print the event log")
    log.add_argument("--after", type=int, default=0)
    log.add_argument("--repo")
    log.add_argument("--kind", help='an event kind, or a family such as "pr.*"')
    log.add_argument("--limit", type=int, default=100)
    sub.add_parser("repos", help="list the tracked repositories")
    enrich = sub.add_parser("enrich", help="run the enricher (needs TRACKER_ENRICH=1 and a model)")
    enrich.add_argument("--repo")
    mcp = sub.add_parser("mcp", help="the MCP query server")
    mcp.add_argument("--http", action="store_true", help="streamable HTTP instead of stdio")
    mcp.add_argument("--host", default="127.0.0.1")
    mcp.add_argument("--port", type=int, default=9950)
    graph = sub.add_parser("graph", help="build or ask the code graph").add_subparsers(dest="question",
                                                                                         required=True)
    build = graph.add_parser("build", help="build from the log and the mirrors, without fetching")
    build.add_argument("--repo")
    for name, (args, _) in QUESTIONS.items():
        q = graph.add_parser(name)
        for arg in args:
            q.add_argument(arg, nargs="?" if arg == "end" else None)
        q.add_argument("--repo", help="repository key (needed when several are tracked)")
        q.add_argument("--at", help="branch, tag or sha (default: the tip)")
        if name == "find":
            q.add_argument("--kind")
            q.add_argument("--limit", type=int, default=50)
    return parser


def _spec(settings: Settings, key: str | None) -> RepoSpec:
    if key is None and len(settings.repos) == 1:
        return settings.repos[0]
    for spec in settings.repos:
        if spec.key == key:
            return spec
    raise SystemExit(f"say which repository with --repo: one of {', '.join(s.key for s in settings.repos)}"
                     if key is None else f"{key} is not tracked (TRACKER_REPOS)")


def _graph(settings: Settings, args: argparse.Namespace) -> int:
    store = Store(settings.db_path)
    graph = GraphStore(settings.graph_db_path)
    tracker = Tracker(settings, store)
    try:
        if args.question == "build":
            specs = [_spec(settings, args.repo)] if args.repo else settings.repos
            with single_writer(settings.db_path):
                builder = GraphBuilder(settings, store, graph)
                for spec in specs:
                    print(json.dumps({"repo": spec.key, **builder.build(spec, tracker.mirror(spec))}))
            return 0
        spec = _spec(settings, args.repo)
        try:
            answer = QUESTIONS[args.question][1](GraphQuery(graph, tracker.mirror(spec)), spec.key, args)
        except NotFound as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(answer, indent=2))
        return 0
    finally:
        graph.close()
        store.close()


def _enrich(settings: Settings, args: argparse.Namespace) -> int:
    if not settings.enrich_enabled:
        print("the enricher is off: set TRACKER_ENRICH=1 (and a model, TRACKER_LLM_PROVIDER)", file=sys.stderr)
        return 2
    specs = [_spec(settings, args.repo)] if args.repo else settings.repos
    with single_writer(settings.db_path):
        store, graph = Store(settings.db_path), GraphStore(settings.graph_db_path)
        try:
            tracker = Tracker(settings, store, graph=graph)
            assert tracker.enricher is not None
            for spec in specs:
                counts = asyncio.run(tracker.enricher.run(spec, tracker.mirror(spec)))
                print(json.dumps({"repo": spec.key, "enriched": counts}))
        finally:
            graph.close()
            store.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = Settings()

    if args.command == "serve":  # pragma: no cover - runs until stopped
        import uvicorn

        from repo_tracker.service import create_app

        uvicorn.run(create_app(settings), host=args.host, port=args.port)
        return 0
    if args.command == "mcp":  # pragma: no cover - runs until stopped
        from repo_tracker.mcp_server import run

        run(args.http, args.host, args.port)
        return 0
    if args.command == "graph":
        return _graph(settings, args)
    if args.command == "enrich":
        return _enrich(settings, args)
    if args.command == "sync":
        if args.repo and args.repo not in {s.key for s in settings.repos}:
            print(f"{args.repo} is not tracked (TRACKER_REPOS)", file=sys.stderr)
            return 2
        with single_writer(settings.db_path):
            store = Store(settings.db_path)
            graph = GraphStore(settings.graph_db_path) if settings.graph_enabled else None
            try:
                reports = Tracker(settings, store, graph=graph).sync_all(args.repo)
            finally:
                store.close()
                if graph is not None:
                    graph.close()
        for report in reports:
            print(json.dumps(report.as_dict()))
        return 0 if all(not r.errors for r in reports) else 1
    store = Store(settings.db_path)
    try:
        if args.command == "events":
            for event in store.events(args.after, args.repo, args.kind, args.limit):
                print(json.dumps(event))
        else:
            for row in store.repos():
                print(json.dumps(row))
    finally:
        store.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
