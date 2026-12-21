"""Line coverage of the C++ services from one or more Cobertura files (Coverage-Services.ps1).

Microsoft.CodeCoverage.Console (Visual Studio Build Tools) writes Cobertura with each source
file split over several <class> entries (one per namespace) and no branch data for native
code. This script merges every report it is given (unit tests, the white-box ecosystem run)
into one hit count per (file, line), keeps only the service sources under --root, and checks
them against a thresholds file:

    {"default_min": 0, "groups": {"key paths": {"min": 90, "files": ["validator/rules.cpp", ...]}}}

A file in a group must reach that group's minimum line coverage; files in no group use
default_min. Prints a table, writes summary.json and summary.md to --out, and exits 1 when
a threshold is missed (2 for bad input).

    python coverage_report.py --root services --thresholds t.json --out dir a.xml [b.xml ...]

--skip-group NAME (repeatable) leaves a group's files ungated, e.g. "msmq" when the MSMQ
integration tests could not run.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

# Sources that are not ours or not product code.
EXCLUDE = ("tests/*", "third_party/*", "build/*", "*/_deps/*", "_deps/*")


@dataclass
class FileCoverage:
    path: str                                   # relative to --root, forward slashes
    hits: dict[int, int] = field(default_factory=dict)

    @property
    def valid(self) -> int:
        return len(self.hits)

    @property
    def covered(self) -> int:
        return sum(1 for h in self.hits.values() if h > 0)

    @property
    def percent(self) -> float:
        return 100.0 if self.valid == 0 else round(100.0 * self.covered / self.valid, 1)

    def uncovered_ranges(self) -> list[str]:
        """Uncovered line numbers as compact ranges: ['12-15', '40']."""
        lines = sorted(n for n, h in self.hits.items() if h == 0)
        out: list[str] = []
        start = prev = None
        for n in lines:
            if start is None:
                start = prev = n
            elif n == prev + 1:  # type: ignore[operator]
                prev = n
            else:
                out.append(f"{start}" if start == prev else f"{start}-{prev}")
                start = prev = n
        if start is not None:
            out.append(f"{start}" if start == prev else f"{start}-{prev}")
        return out


def relative(filename: str, root: Path) -> str | None:
    """The source path relative to root (case-insensitive, either slash), or None if outside."""
    f = filename.replace("\\", "/").lower()
    r = str(root).replace("\\", "/").lower().rstrip("/") + "/"
    if not f.startswith(r):
        return None
    rel = filename.replace("\\", "/")[len(r):]
    if any(fnmatch.fnmatch(rel.lower(), pat) for pat in EXCLUDE):
        return None
    return str(PurePosixPath(rel))


def merge(reports: list[Path], root: Path) -> dict[str, FileCoverage]:
    files: dict[str, FileCoverage] = {}
    for report in reports:
        tree = ET.parse(report)
        for cls in tree.iter("class"):
            rel = relative(cls.get("filename", ""), root)
            if rel is None:
                continue
            fc = files.setdefault(rel, FileCoverage(rel))
            for line in cls.iter("line"):
                n, h = int(line.get("number", "0")), int(line.get("hits", "0"))
                fc.hits[n] = max(fc.hits.get(n, 0), h)
    return files


def check(files: dict[str, FileCoverage], thresholds: dict, skip_groups: tuple[str, ...] = ()) -> list[dict]:
    """One row per file: path, group, percent, minimum, ok, uncovered ranges."""
    groups: dict[str, dict] = {k: v for k, v in thresholds.get("groups", {}).items() if k not in skip_groups}
    default_min = float(thresholds.get("default_min", 0))
    member = {f: name for name, g in groups.items() for f in g.get("files", [])}
    missing = sorted(f for f in member if f not in files)
    rows = []
    for path in sorted(files):
        fc = files[path]
        group = member.get(path, "")
        minimum = float(groups[group]["min"]) if group else default_min
        rows.append({"file": path, "group": group, "lines": fc.valid, "covered": fc.covered,
                     "percent": fc.percent, "min": minimum, "ok": fc.percent >= minimum,
                     "uncovered": fc.uncovered_ranges()})
    for path in missing:  # a key file with no coverage data at all is a failure, not a pass
        rows.append({"file": path, "group": member[path], "lines": 0, "covered": 0, "percent": 0.0,
                     "min": float(groups[member[path]]["min"]), "ok": False, "uncovered": ["(no data)"]})
    return rows


def totals(rows: list[dict]) -> dict:
    lines = sum(r["lines"] for r in rows)
    covered = sum(r["covered"] for r in rows)
    return {"lines": lines, "covered": covered, "percent": round(100.0 * covered / lines, 1) if lines else 100.0}


def markdown(rows: list[dict]) -> str:
    t = totals(rows)
    out = ["| File | Group | Lines | Covered | % | Min | |", "|---|---|---:|---:|---:|---:|---|"]
    for r in rows:
        out.append(f"| {r['file']} | {r['group']} | {r['lines']} | {r['covered']} | {r['percent']} | "
                   f"{r['min']:g} | {'ok' if r['ok'] else 'BELOW'} |")
    out.append(f"| **total** | | {t['lines']} | {t['covered']} | {t['percent']} | | |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--thresholds", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--skip-group", action="append", default=[])
    ap.add_argument("reports", type=Path, nargs="+")
    a = ap.parse_args(argv)
    try:
        thresholds = json.loads(a.thresholds.read_text(encoding="utf-8"))
        files = merge(a.reports, a.root.resolve())
    except (OSError, ET.ParseError, json.JSONDecodeError) as e:
        print(f"coverage_report: {e}", file=sys.stderr)
        return 2
    if not files:
        print(f"coverage_report: no sources under {a.root} in {', '.join(map(str, a.reports))}", file=sys.stderr)
        return 2
    unknown = [g for g in a.skip_group if g not in thresholds.get("groups", {})]
    if unknown:
        print(f"coverage_report: unknown group(s): {', '.join(unknown)}", file=sys.stderr)
        return 2
    rows = check(files, thresholds, tuple(a.skip_group))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "summary.json").write_text(json.dumps({"files": rows, "total": totals(rows)}, indent=2),
                                        encoding="utf-8")
    (a.out / "summary.md").write_text(markdown(rows), encoding="utf-8")
    width = max(len(r["file"]) for r in rows)
    for r in rows:
        flag = "" if r["ok"] else f"   BELOW {r['min']:g}%: lines {', '.join(r['uncovered'][:12])}"
        print(f"{r['file']:<{width}}  {r['percent']:5.1f}%  ({r['covered']}/{r['lines']}){flag}")
    t = totals(rows)
    print(f"{'total':<{width}}  {t['percent']:5.1f}%  ({t['covered']}/{t['lines']})")
    failed = [r["file"] for r in rows if not r["ok"]]
    if failed:
        print(f"coverage below threshold: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
