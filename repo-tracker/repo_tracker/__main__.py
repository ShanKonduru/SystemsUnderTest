"""Command line.

python -m repo_tracker serve [--host 127.0.0.1] [--port 8950]   the service (polls every TRACKER_POLL_SECONDS)
python -m repo_tracker sync [--repo KEY]                          sync once and print what happened (exit 1 on errors)
python -m repo_tracker events [--after N] [--repo KEY] [--kind K] [--limit N]   print the log as JSON lines
python -m repo_tracker repos                                      the tracked repositories and their last sync
"""

from __future__ import annotations

import argparse
import json
import sys

from harbor_agents.lock import single_writer

from repo_tracker.config import Settings
from repo_tracker.store import Store
from repo_tracker.sync import Tracker


def main(argv: list[str] | None = None) -> int:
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
    args = parser.parse_args(argv)
    settings = Settings()

    if args.command == "serve":  # pragma: no cover - runs until stopped
        import uvicorn

        from repo_tracker.service import create_app

        uvicorn.run(create_app(settings), host=args.host, port=args.port)
        return 0
    if args.command == "sync":
        if args.repo and args.repo not in {s.key for s in settings.repos}:
            print(f"{args.repo} is not tracked (TRACKER_REPOS)", file=sys.stderr)
            return 2
        with single_writer(settings.db_path):
            store = Store(settings.db_path)
            try:
                reports = Tracker(settings, store).sync_all(args.repo)
            finally:
                store.close()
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
