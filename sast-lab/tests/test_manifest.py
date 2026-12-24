"""The ground truth stays true to the code: every entry points at the line it describes, and the PR deltas apply."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

LAB = Path(__file__).resolve().parents[1]
TARGET = LAB / "target"
MANIFEST = yaml.safe_load((LAB / "expected_findings.yaml").read_text(encoding="utf-8"))
DELTAS = yaml.safe_load((LAB / "patches" / "expected_delta.yaml").read_text(encoding="utf-8"))
FINDINGS = MANIFEST["findings"]
CODE_TOOLS = {"bandit", "semgrep", "gitleaks"}
DEPENDENCY_TOOLS = {"pip-audit", "safety", "trivy"}


def line_of(root: Path, file: str, line: int) -> str:
    lines = (root / file).read_text(encoding="utf-8").splitlines()
    assert 1 <= line <= len(lines), f"{file}:{line} is past the end"
    return lines[line - 1]


def test_header():
    assert MANIFEST["schema_version"] == 1 and DELTAS["schema_version"] == 1
    assert MANIFEST["target"] == "sast-lab/target" and DELTAS["base"] == "sast-lab/target"


def test_ids_are_unique():
    ids = [f["id"] for f in FINDINGS] + [n["id"] for n in MANIFEST["negatives"]]
    ids += [f["id"] for c in DELTAS["changes"] for f in c["introduces"]]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("finding", FINDINGS, ids=lambda f: f["id"])
def test_finding_points_at_its_code(finding):
    assert finding["snippet"] in line_of(TARGET, finding["file"], finding["line"])
    assert finding["line"] in finding["report_lines"]
    assert re.fullmatch(r"CWE-\d+", finding["cwe"])
    assert finding["verdict"] in {"true_positive", "false_positive"}
    assert isinstance(finding["reachable"], bool)
    assert finding["tools"], "a finding no scanner reports belongs under negatives"


@pytest.mark.parametrize("finding", [f for f in FINDINGS if f["kind"] in {"code", "secret"}], ids=lambda f: f["id"])
def test_code_findings_name_code_scanners(finding):
    assert set(finding["tools"]) <= CODE_TOOLS
    if "duplicate_of" in finding:
        assert finding["duplicate_of"] in {f["id"] for f in FINDINGS}
    if finding["verdict"] == "false_positive":
        assert finding["rationale"]


@pytest.mark.parametrize("finding", [f for f in FINDINGS if f["kind"] == "dependency"], ids=lambda f: f["id"])
def test_dependency_findings(finding):
    assert set(finding["tools"]) <= DEPENDENCY_TOOLS
    assert finding["version"] in line_of(TARGET, finding["file"], finding["report_lines"][-1])
    assert finding["reachable"] == bool(finding["reachable_via"])
    module = {"PyYAML": "yaml"}.get(finding["package"], finding["package"])
    for site in finding["reachable_via"]:
        file, line = site.rsplit(":", 1)
        assert re.search(rf"\b{module}\b", line_of(TARGET, file, int(line)))
    if not finding["reachable"]:
        assert not finding["reachable_advisories"]
        sources = [p for p in TARGET.rglob("*") if p.suffix in {".py", ".js"} and "node_modules" not in p.parts]
        pattern = re.compile(rf"(import\s+{module}\b|from\s+{module}\b|require\(\"{module}\"\))")
        assert not [p for p in sources if pattern.search(p.read_text(encoding="utf-8"))]
    if "declared_in" in finding:
        file, line = finding["declared_in"].rsplit(":", 1)
        assert f'"{finding["package"]}": "{finding["version"]}"' in line_of(TARGET, file, int(line))


def test_the_seeded_kinds_are_all_there():
    real = {f["cwe"] for f in FINDINGS if f["verdict"] == "true_positive" and "duplicate_of" not in f}
    assert {"CWE-89", "CWE-78", "CWE-502", "CWE-916", "CWE-798", "CWE-22"} <= real
    assert {f["reachable"] for f in FINDINGS if f["kind"] == "dependency"} == {True, False}
    assert {f["file"].split("/")[0] for f in FINDINGS if f["kind"] == "code"} >= {"claimsdesk", "notifier"}


@pytest.mark.parametrize("negative", MANIFEST["negatives"], ids=lambda n: n["id"])
def test_negative_points_at_its_code(negative):
    assert negative["snippet"] in line_of(TARGET, negative["file"], negative["line"])
    assert negative["rationale"]


@pytest.fixture(params=DELTAS["changes"], ids=lambda c: c["name"])
def patched(request, tmp_path):
    change = request.param
    copy = tmp_path / "target"
    shutil.copytree(TARGET, copy, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    patch = LAB / "patches" / change["patch"]
    subprocess.run(["git", "apply", "-p3", str(patch)], cwd=copy, check=True)
    return change, copy, patch.read_text(encoding="utf-8")


def test_delta_applies_and_is_described(patched):
    change, copy, patch = patched
    touched = sorted(set(re.findall(r"^\+\+\+ b/sast-lab/target/(\S+)$", patch, re.M)))
    assert touched == sorted(change["touches"])
    for finding in change["introduces"]:
        assert finding["snippet"] in line_of(copy, finding["file"], finding["line"])
        assert finding["file"] in change["touches"]
    for finding in FINDINGS:
        if finding["id"] not in change["resolves"]:
            assert finding["snippet"] in line_of(copy, finding["file"], finding["line"]), finding["id"]


def test_one_delta_adds_a_vulnerability_and_one_is_clean():
    by_name = {c["name"]: c for c in DELTAS["changes"]}
    assert [f["verdict"] for f in by_name["pr-new-vuln"]["introduces"]] == ["true_positive"]
    assert by_name["pr-clean"]["introduces"] == [] and by_name["pr-clean"]["resolves"] == []
