"""How close the tracker's suspects come to the RCA lab's known culprits (local only; needs the private key).

    python tools\\eval_suspects.py                         :: deterministic suspects for every lab ticket
    python tools\\eval_suspects.py --analyses              :: also score the enricher's stored issue analyses
    python tools\\eval_suspects.py --key D:\\keys\\answer-key.yaml --repo github:owner/name

The tracker must already track this repository and have synced it (issues and graph). Each ticket is matched to its
issue by title (rca-lab/tickets/*.md). Per ticket with a code culprit: the rank of the first suspect in the
culprit's file (file@k) and of the first whose lines are within 3 of the culprit line (line@k, the scorer's
citation rule), and whether the culprit's introducing commit is among the suspect commits. Prints totals only per
ticket slug: no culprit, file or line is printed, so the output can be shared.

The answer key is read here and nowhere else; the tracker never reads rca-lab/private/.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAB = ROOT.parent / "rca-lab"
sys.path.insert(0, str(ROOT))


def _titles() -> dict[str, str]:
    out = {}
    for path in sorted((LAB / "tickets").glob("*.md")):
        m = re.search(r'^title:\s*"?(.*?)"?\s*$', path.read_text(encoding="utf-8"), re.MULTILINE)
        if m:
            out[m.group(1)] = path.stem
    return out


def _first(ranks: list[int]) -> str:
    return str(min(ranks)) if ranks else "-"


def main(argv: list[str] | None = None) -> int:
    import yaml

    from repo_tracker.components import open_components
    from repo_tracker.config import Settings
    from repo_tracker.graph import GraphQuery, NotFound
    from repo_tracker.sync import Tracker

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--key", default=os.environ.get("RCA_LAB_KEY_PATH", str(LAB / "private" / "answer-key.yaml")))
    p.add_argument("--repo", help="repository key (default: the only tracked one)")
    p.add_argument("--analyses", action="store_true", help="also score the stored LLM issue analyses")
    p.add_argument("--limit", type=int, default=20)
    args = p.parse_args(argv)

    key = yaml.safe_load(Path(args.key).read_text(encoding="utf-8"))
    entries = key["tickets"].values() if isinstance(key["tickets"], dict) else key["tickets"]
    tickets = {t["slug"]: t for t in entries}
    settings = Settings()
    spec = next(s for s in settings.repos if args.repo in (None, s.key))
    parts = open_components(settings, graph=True, vectors=False)
    graph, store = parts.graph, parts.store
    assert graph is not None
    q = GraphQuery(graph, Tracker(settings, store).mirror(spec))
    by_title = _titles()
    issues = {i["title"]: i["number"] for i in q.issues(spec.key, limit=1000)}

    rows, file_hits, line_hits, commit_hits, scored = [], 0, 0, 0, 0
    a_file = a_line = a_scored = 0
    for title, slug in sorted(by_title.items(), key=lambda x: tickets.get(x[1], {}).get("order", 0)):
        t, number = tickets.get(slug), issues.get(title)
        culprit = (t or {}).get("culprit") or {}
        if not t or number is None or not culprit.get("path"):
            continue
        try:
            found = q.suspects(spec.key, number, limit=args.limit)
        except NotFound:
            continue
        lo, hi = (culprit.get("range") or [culprit["line"], culprit["line"]])[:2] if culprit.get("line") else (0, 0)
        in_file = [i + 1 for i, s in enumerate(found["suspects"]) if s["path"] == culprit["path"]]
        near = [i + 1 for i, s in enumerate(found["suspects"]) if s["path"] == culprit["path"]
                and s["line_start"] - 3 <= hi and s["line_end"] + 3 >= lo]
        intro = str(t.get("introduced_by") or "")
        commit_ok = bool(intro) and any(c["sha"].startswith(intro) or intro.startswith(c["sha"][:len(intro)])
                                        for c in found["commits"])
        scored += 1
        file_hits += bool(in_file)
        line_hits += bool(near)
        commit_hits += commit_ok
        row = f"{slug:34} #{number:<4} file@{_first(in_file):>3}  line@{_first(near):>3}  commit {'yes' if commit_ok else 'no '}"
        if args.analyses:
            analysis = graph.analysis(spec.key, "issue", str(number))
            if analysis:
                a_scored += 1
                ids = [s.get("symbol", "") for s in analysis.get("suspects", [])]
                a_in = [i + 1 for i, sid in enumerate(ids) if sid.split("::")[0] == culprit["path"]]
                a_near = [i + 1 for i, sid in enumerate(ids) if sid.split("::")[0] == culprit["path"]
                          and any(s["id"] == sid and s["line_start"] - 3 <= hi and s["line_end"] + 3 >= lo
                                  for s in found["suspects"])]
                a_file += bool(a_in)
                a_line += bool(a_near)
                row += f"   llm file@{_first(a_in):>3} line@{_first(a_near):>3}"
            else:
                row += "   llm (no analysis)"
        rows.append(row)
    print("\n".join(rows))
    print(f"\n{scored} tickets with a code culprit: culprit file in the top {args.limit} for {file_hits}, "
          f"culprit lines for {line_hits}, introducing commit for {commit_hits}")
    if args.analyses:
        print(f"LLM analyses for {a_scored}: culprit file named for {a_file}, culprit lines for {a_line}")
    parts.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
