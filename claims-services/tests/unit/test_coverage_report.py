"""scripts/coverage_report.py: merging Cobertura reports and checking line-coverage thresholds."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from conftest import SCRIPTS_DIR

_spec = importlib.util.spec_from_file_location("coverage_report", SCRIPTS_DIR / "coverage_report.py")
assert _spec and _spec.loader
cr = importlib.util.module_from_spec(_spec)
sys.modules["coverage_report"] = cr  # dataclasses look their module up
_spec.loader.exec_module(cr)

ROOT = Path(r"C:\repo\services")


def cobertura(path: Path, classes: list[tuple[str, dict[int, int]]]) -> Path:
    """classes: (filename, {line: hits}); the same file may appear in several classes."""
    xml = ['<?xml version="1.0"?><coverage><packages><package name="p"><classes>']
    for filename, lines in classes:
        xml.append(f'<class name="c" filename="{filename}"><lines>')
        xml += [f'<line number="{n}" hits="{h}"/>' for n, h in lines.items()]
        xml.append("</lines></class>")
    xml.append("</classes></package></packages></coverage>")
    path.write_text("".join(xml), encoding="utf-8")
    return path


def test_relative_keeps_service_sources_only():
    assert cr.relative(r"C:\repo\services\validator\rules.cpp", ROOT) == "validator/rules.cpp"
    assert cr.relative(r"c:\REPO\services\common\util.cpp", ROOT) == "common/util.cpp", "case-insensitive"
    assert cr.relative(r"C:\repo\services\tests\test_util.cpp", ROOT) is None
    assert cr.relative(r"C:\repo\services\third_party\sqlite\sqlite3.c", ROOT) is None
    assert cr.relative(r"C:\repo\services\build\Debug\_deps\googletest-src\x.cc", ROOT) is None
    assert cr.relative(r"C:\Program Files\MSVC\include\vector", ROOT) is None


def test_merge_takes_the_union_of_classes_and_reports(tmp_path):
    a = cobertura(tmp_path / "a.xml", [(rf"{ROOT}\common\util.cpp", {1: 0, 2: 3}),
                                       (rf"{ROOT}\common\util.cpp", {3: 0})])
    b = cobertura(tmp_path / "b.xml", [(rf"{ROOT}\common\util.cpp", {1: 2, 3: 0}),
                                       (rf"{ROOT}\tests\test_util.cpp", {1: 1})])
    files = cr.merge([a, b], ROOT)
    assert list(files) == ["common/util.cpp"]
    fc = files["common/util.cpp"]
    assert (fc.valid, fc.covered, fc.percent) == (3, 2, 66.7)
    assert fc.uncovered_ranges() == ["3"]


def test_uncovered_ranges_are_compact():
    fc = cr.FileCoverage("x", {n: 0 for n in (1, 2, 3, 7, 9, 10)} | {4: 1, 8: 1})
    assert fc.uncovered_ranges() == ["1-3", "7", "9-10"]


def test_check_gates_groups_and_fails_on_missing_key_files():
    files = {"validator/rules.cpp": cr.FileCoverage("validator/rules.cpp", {1: 1, 2: 1, 3: 0, 4: 1}),
             "common/service_host.cpp": cr.FileCoverage("common/service_host.cpp", {1: 0})}
    thresholds = {"default_min": 0, "groups": {
        "key": {"min": 95, "files": ["validator/rules.cpp", "adjudicator/formula.cpp"]}}}
    rows = {r["file"]: r for r in cr.check(files, thresholds)}
    assert rows["validator/rules.cpp"]["ok"] is False and rows["validator/rules.cpp"]["percent"] == 75.0
    assert rows["common/service_host.cpp"]["ok"] is True, "ungrouped files use default_min"
    assert rows["adjudicator/formula.cpp"]["ok"] is False, "a key file with no data is a failure"
    skipped = {r["file"]: r for r in cr.check(files, thresholds, ("key",))}
    assert all(r["ok"] for r in skipped.values()) and "adjudicator/formula.cpp" not in skipped


def test_main_writes_summaries_and_sets_the_exit_code(tmp_path, capsys):
    report = cobertura(tmp_path / "r.xml", [(rf"{ROOT}\validator\rules.cpp", {1: 1, 2: 0})])
    t = tmp_path / "t.json"
    t.write_text(json.dumps({"groups": {"key": {"min": 90, "files": ["validator/rules.cpp"]}}}), encoding="utf-8")
    out = tmp_path / "out"
    assert cr.main(["--root", str(ROOT), "--thresholds", str(t), "--out", str(out), str(report)]) == 1
    assert "BELOW 90%: lines 2" in capsys.readouterr().out
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["total"] == {"lines": 2, "covered": 1, "percent": 50.0}
    assert "| validator/rules.cpp | key | 2 | 1 | 50.0 | 90 | BELOW |" in (out / "summary.md").read_text(encoding="utf-8")
    assert cr.main(["--root", str(ROOT), "--thresholds", str(t), "--out", str(out), "--skip-group", "key",
                    str(report)]) == 0


@pytest.mark.parametrize("problem", ["no sources", "bad xml", "unknown group"])
def test_bad_input_is_exit_code_2(tmp_path, problem):
    t = tmp_path / "t.json"
    t.write_text('{"groups": {}}', encoding="utf-8")
    report = cobertura(tmp_path / "r.xml", [(rf"{ROOT}\common\util.cpp", {1: 1})])
    args = ["--root", str(ROOT), "--thresholds", str(t), "--out", str(tmp_path / "o")]
    if problem == "no sources":
        report = cobertura(tmp_path / "r.xml", [(r"C:\elsewhere\x.cpp", {1: 1})])
    elif problem == "bad xml":
        report.write_text("<coverage", encoding="utf-8")
    else:
        args += ["--skip-group", "nope"]
    assert cr.main([*args, str(report)]) == 2


def test_the_repo_thresholds_name_real_source_files():
    repo_services = SCRIPTS_DIR.parent / "services"
    thresholds = json.loads((repo_services / "coverage-thresholds.json").read_text(encoding="utf-8"))
    for name, group in thresholds["groups"].items():
        assert 0 < group["min"] <= 100, name
        for f in group["files"]:
            assert (repo_services / f).is_file(), f"{name}: {f} does not exist"
