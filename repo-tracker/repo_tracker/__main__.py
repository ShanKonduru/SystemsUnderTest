"""Command line.

python -m repo_tracker serve [--host 127.0.0.1] [--port 8950]   the service (polls every TRACKER_POLL_SECONDS)
python -m repo_tracker sync [--repo KEY]                          sync once (and build the graph); exit 1 on errors
python -m repo_tracker events [--after N] [--repo KEY] [--kind K] [--limit N]   print the log as JSON lines
python -m repo_tracker repos                                      the tracked repositories and their last sync

python -m repo_tracker graph build [--repo KEY]                   build the graph from the log and mirrors (no fetch)
python -m repo_tracker graph reset [--repo KEY]                   empty the graph (the next build replays the log)
python -m repo_tracker graph stats|find|symbol|source|callers|callees|tests|file|changes|commit|pull|issue|
                             suspects|release ...                 ask the graph; prints JSON (see --help of each)
python -m repo_tracker enrich [--repo KEY]                        run the enricher (LLM) on what is new, no fetch
python -m repo_tracker mcp [--http] [--port 9950]                 the MCP query server (stdio, or HTTP + token)

python -m repo_tracker search "text" [--repo KEY] [--kind symbol,issue] [--limit N]   similarity search
python -m repo_tracker vectors stats|refresh [--repo KEY]|clear [--repo KEY] [--model NAME]

python -m repo_tracker db upgrade [REV] | downgrade REV | current | history | revision -m MSG [--autogenerate]
                                                                  Alembic on TRACKER_DATABASE_URL
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from harbor_agents.lock import single_writer

from repo_tracker.components import Components, open_components
from repo_tracker.config import Settings
from repo_tracker.graph import GraphBuilder, GraphQuery, NotFound
from repo_tracker.repos import RepoSpec
from repo_tracker.sync import Tracker
from repo_tracker.vectors import KINDS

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
    reset = graph.add_parser("reset", help="empty the graph; the next build replays the event log")
    reset.add_argument("--repo")
    for name, (args, _) in QUESTIONS.items():
        q = graph.add_parser(name)
        for arg in args:
            q.add_argument(arg, nargs="?" if arg == "end" else None)
        q.add_argument("--repo", help="repository key (needed when several are tracked)")
        q.add_argument("--at", help="branch, tag or sha (default: the tip)")
        if name == "find":
            q.add_argument("--kind")
            q.add_argument("--limit", type=int, default=50)
    search = sub.add_parser("search", help="similarity search over the embedded graph")
    search.add_argument("q")
    search.add_argument("--repo")
    search.add_argument("--kind", help=f"comma-separated: {','.join(KINDS)}")
    search.add_argument("--limit", type=int, default=10)
    vectors = sub.add_parser("vectors", help="the vector index").add_subparsers(dest="action", required=True)
    vectors.add_parser("stats", help="embedded documents by repository, model and kind")
    refresh = vectors.add_parser("refresh", help="embed what changed, from the graph (no fetch)")
    refresh.add_argument("--repo")
    clear = vectors.add_parser("clear", help="delete embeddings (all, or of one repository or model)")
    clear.add_argument("--repo")
    clear.add_argument("--model")
    db = sub.add_parser("db", help="database migrations (Alembic)").add_subparsers(dest="action", required=True)
    up = db.add_parser("upgrade", help="migrate to a revision (default: head)")
    up.add_argument("revision", nargs="?", default="head")
    down = db.add_parser("downgrade", help="migrate back to a revision (base = empty)")
    down.add_argument("revision")
    db.add_parser("current", help="the database's revision")
    db.add_parser("history", help="every migration")
    rev = db.add_parser("revision", help="write a new migration (after changing repo_tracker/db/schema.py)")
    rev.add_argument("-m", "--message", required=True)
    rev.add_argument("--autogenerate", action="store_true", help="diff the database against schema.py")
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
    parts = open_components(settings, graph=True, vectors=False)
    assert parts.graph is not None
    tracker = Tracker(settings, parts.store)
    try:
        if args.question in ("build", "reset"):
            specs = [_spec(settings, args.repo)] if args.repo else settings.repos
            with single_writer(settings.db_path):
                if args.question == "reset":
                    for spec in specs:
                        parts.graph.clear(spec.key)
                        print(json.dumps({"repo": spec.key, "reset": True}))
                    return 0
                builder = GraphBuilder(settings, parts.store, parts.graph)
                for spec in specs:
                    print(json.dumps({"repo": spec.key, **builder.build(spec, tracker.mirror(spec))}))
            return 0
        spec = _spec(settings, args.repo)
        try:
            answer = QUESTIONS[args.question][1](GraphQuery(parts.graph, tracker.mirror(spec)), spec.key, args)
        except NotFound as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(answer, indent=2))
        return 0
    finally:
        parts.close()


def _vectors(settings: Settings, args: argparse.Namespace) -> int:
    parts: Components = open_components(settings, graph=True, vectors=True)
    index = parts.vectors
    assert index is not None
    try:
        if args.command == "search":
            kinds = [k for k in (args.kind or "").split(",") if k] or None
            for hit in index.search(args.q, args.repo, kinds, args.limit):
                print(json.dumps(hit))
        elif args.action == "stats":
            print(json.dumps({"model": index.model, "counts": index.stats()}, indent=2))
        elif args.action == "refresh":
            specs = [_spec(settings, args.repo)] if args.repo else settings.repos
            tracker = Tracker(settings, parts.store)
            with single_writer(settings.db_path):
                for spec in specs:
                    print(json.dumps({"repo": spec.key, **index.refresh(spec.key, tracker.mirror(spec))}))
        else:
            with single_writer(settings.db_path):
                print(json.dumps({"deleted": index.clear(args.repo, args.model)}))
        return 0
    finally:
        parts.close()


def _db(settings: Settings, args: argparse.Namespace) -> int:
    from alembic import command

    from repo_tracker.db import Database
    from repo_tracker.db.migrate import alembic_config, current

    db = Database(settings.database)
    try:
        cfg = alembic_config(db)
        if args.action == "upgrade":
            command.upgrade(cfg, args.revision)
        elif args.action == "downgrade":
            command.downgrade(cfg, args.revision)
        elif args.action == "history":
            command.history(cfg)
        elif args.action == "revision":
            command.revision(cfg, message=args.message, autogenerate=args.autogenerate)
        print(json.dumps({"database": db.engine.url.render_as_string(hide_password=True),
                          "revision": current(db)}))
        return 0
    finally:
        db.close()


def _enrich(settings: Settings, args: argparse.Namespace) -> int:
    if not settings.enrich_enabled:
        print("the enricher is off: set TRACKER_ENRICH=1 (and a model, TRACKER_LLM_PROVIDER)", file=sys.stderr)
        return 2
    specs = [_spec(settings, args.repo)] if args.repo else settings.repos
    parts = open_components(settings, graph=True, vectors=False)
    try:
        with single_writer(settings.db_path):
            tracker = Tracker(settings, parts.store, graph=parts.graph)
            assert tracker.enricher is not None
            for spec in specs:
                counts = asyncio.run(tracker.enricher.run(spec, tracker.mirror(spec)))
                print(json.dumps({"repo": spec.key, "enriched": counts}))
    finally:
        parts.close()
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
    if args.command in ("search", "vectors"):
        return _vectors(settings, args)
    if args.command == "db":
        return _db(settings, args)
    if args.command == "sync":
        if args.repo and args.repo not in {s.key for s in settings.repos}:
            print(f"{args.repo} is not tracked (TRACKER_REPOS)", file=sys.stderr)
            return 2
        with single_writer(settings.db_path):
            parts = open_components(settings)
            try:
                reports = Tracker(settings, parts.store, graph=parts.graph, vectors=parts.vectors).sync_all(args.repo)
            finally:
                parts.close()
        for report in reports:
            print(json.dumps(report.as_dict()))
        return 0 if all(not r.errors for r in reports) else 1
    parts = open_components(settings, graph=False)
    try:
        if args.command == "events":
            for event in parts.store.events(args.after, args.repo, args.kind, args.limit):
                print(json.dumps(event))
        else:
            for row in parts.store.repos():
                print(json.dumps(row))
    finally:
        parts.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
