"""Run the scanners on a SAST lab target and check them against the ground truth, both ways.

    python tools/scan.py                                   # target/ against expected_findings.yaml
    python tools/scan.py --delta pr-new-vuln               # a patched copy of target/ against base + delta
    python tools/scan.py --target <dir> --manifest <yaml>

Every report must match a manifest entry (file, a line in report_lines, the rule under that scanner's tools), and
every rule a manifest entry lists must be reported. Scanners not on the PATH are skipped (semgrep: SEMGREP=<exe>).
Local only: it needs the scanners and, for semgrep, pip-audit and trivy, the network. Exit 1 on any mismatch.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

LAB = Path(__file__).resolve().parents[1]
SEMGREP_CONFIGS = ["p/default", "p/python", "p/flask", "p/javascript", "p/security-audit"]


def _run(cmd: list[str], cwd: Path) -> str:
    env = dict(os.environ, PYTHONUTF8="1")
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", env=env, check=False).stdout


def _norm(path: str) -> str:
    return path.replace("\\", "/").removeprefix("./")


def bandit(target: Path, exe: str) -> set[tuple]:
    data = json.loads(_run([exe, "-r", ".", "-f", "json", "-q"], target))
    return {("bandit", _norm(r["filename"]), r["line_number"], r["test_id"]) for r in data["results"]}


def semgrep(target: Path, exe: str) -> set[tuple]:
    cmd = [exe, "scan", "--no-git-ignore", "--metrics=off", "--json", "-q"]
    for config in SEMGREP_CONFIGS:
        cmd += ["--config", config]
    data = json.loads(_run([*cmd, "."], target))
    return {("semgrep", _norm(r["path"]), r["start"]["line"], r["check_id"]) for r in data["results"]}


def gitleaks(target: Path, exe: str) -> set[tuple]:
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "gitleaks.json"
        _run([exe, "dir", ".", "--no-banner", "-r", str(report)], target)
        data = json.loads(report.read_text(encoding="utf-8") or "[]")
    return {("gitleaks", _norm(f["File"]), f["StartLine"], f["RuleID"]) for f in data}


def pip_audit(target: Path, exe: str) -> set[tuple]:
    data = json.loads(_run([exe, "-r", "requirements.txt", "--no-deps", "-f", "json"], target))
    lines = _requirement_lines(target / "requirements.txt")
    return {("pip-audit", "requirements.txt", lines[d["name"].lower()], v["id"])
            for d in data["dependencies"] for v in d.get("vulns", [])}


def trivy(target: Path, exe: str) -> set[tuple]:
    data = json.loads(_run([exe, "fs", "--scanners", "vuln,secret", "-f", "json", "-q", "."], target))
    found = set()
    for result in data.get("Results", []):
        file = _norm(result["Target"])
        for v in result.get("Vulnerabilities") or []:
            line = (v.get("Locations") or [{}])[0].get("StartLine") or _package_line(target, file, v["PkgName"])
            found.add(("trivy", file, line, v["VulnerabilityID"]))
        for s in result.get("Secrets") or []:
            found.add(("trivy", file, s["StartLine"], s["RuleID"]))
    return found


def _requirement_lines(path: Path) -> dict[str, int]:
    return {line.split("==")[0].strip().lower(): n
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if "==" in line}


def _package_line(target: Path, file: str, package: str) -> int:
    if file.endswith("requirements.txt"):
        return _requirement_lines(target / file)[package.lower()]
    for n, line in enumerate((target / file).read_text(encoding="utf-8").splitlines(), 1):
        if f'"node_modules/{package}"' in line:
            return n
    return 0


SCANNERS = {"bandit": bandit, "semgrep": semgrep, "gitleaks": gitleaks, "pip-audit": pip_audit, "trivy": trivy}


def check(target: Path, manifest: dict, only: list[str] | None = None) -> list[str]:
    problems: list[str] = []
    for tool, scan in SCANNERS.items():
        if only and tool not in only:
            continue
        exe = os.environ.get(tool.upper().replace("-", "_")) or shutil.which(tool)
        if not exe:
            print(f"skip {tool}: not on the PATH")
            continue
        reported = scan(target, exe)
        expected = {(tool, f["file"], line, rule)
                    for f in manifest["findings"] for rule in f.get("tools", {}).get(tool, [])
                    for line in f["report_lines"]}
        unlabelled = {r for r in reported
                      if not any(e[1] == r[1] and e[2] == r[2] and e[3] == r[3] for e in expected)}
        missing = [(f["id"], rule) for f in manifest["findings"] for rule in f.get("tools", {}).get(tool, [])
                   if not any(r[1] == f["file"] and r[2] in f["report_lines"] and r[3] == rule for r in reported)]
        problems += [f"{tool}: not in the manifest: {r[1]}:{r[2]} {r[3]}" for r in sorted(unlabelled)]
        problems += [f"{tool}: listed but not reported: {fid} {rule}" for fid, rule in missing]
        print(f"{tool}: {len(reported)} reports, {len(unlabelled)} unlabelled, {len(missing)} missing")
    return problems


def delta_change(name: str) -> dict:
    deltas = yaml.safe_load((LAB / "patches" / "expected_delta.yaml").read_text(encoding="utf-8"))
    return next(c for c in deltas["changes"] if c["name"] == name)


def apply_delta(name: str, target: Path, manifest: dict, tmp: Path) -> tuple[Path, dict]:
    """A copy of target with the change applied, and the manifest as it should read on the PR's side."""
    change = delta_change(name)
    copy = tmp / "target"
    shutil.copytree(target, copy, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    subprocess.run(["git", "apply", "-p3", str(LAB / "patches" / change["patch"])], cwd=copy, check=True)
    findings = [f for f in manifest["findings"] if f["id"] not in change["resolves"]] + change["introduces"]
    return copy, {**manifest, "findings": findings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", type=Path, default=LAB / "target")
    parser.add_argument("--manifest", type=Path, default=LAB / "expected_findings.yaml")
    parser.add_argument("--delta", help="a change in patches/expected_delta.yaml: scan target/ with it applied")
    parser.add_argument("--only", nargs="*", choices=list(SCANNERS), help="run only these scanners")
    args = parser.parse_args(argv)
    manifest = yaml.safe_load(args.manifest.read_text(encoding="utf-8"))
    if not args.delta:
        problems = check(args.target, manifest, args.only)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            target, manifest = apply_delta(args.delta, args.target, manifest, Path(tmp))
            problems = check(target, manifest, args.only)
    for problem in problems:
        print(problem)
    print("OK" if not problems else f"{len(problems)} mismatches")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
