"""tools/scan.py, with the scanners replaced by their recorded JSON (CI has none of them)."""

import json
from pathlib import Path

import pytest

from tools import scan

LAB = Path(__file__).resolve().parents[1]


def fake_run(outputs):
    def run(cmd, cwd):
        tool = Path(cmd[0]).stem
        if tool == "gitleaks":
            Path(cmd[cmd.index("-r") + 1]).write_text(json.dumps(outputs["gitleaks"]), encoding="utf-8")
            return ""
        return json.dumps(outputs[tool])
    return run


OUTPUTS = {
    "bandit": {"results": [{"filename": ".\\claimsdesk\\cache.py", "line_number": 7, "test_id": "B324"}]},
    "semgrep": {"results": [{"path": "claimsdesk\\cache.py", "start": {"line": 7},
                             "check_id": "python.lang.security.insecure-hash-algorithms-md5.insecure-hash-algorithm-md5"}]},
    "gitleaks": [{"File": "tests/fixtures/sandbox.py", "StartLine": 3, "RuleID": "generic-api-key"}],
    "pip-audit": {"dependencies": [{"name": "PyYAML", "vulns": [{"id": "PYSEC-2021-142"}]}, {"name": "Flask"}]},
    "trivy": {"Results": [
        {"Target": "requirements.txt", "Vulnerabilities": [{"PkgName": "PyYAML", "VulnerabilityID": "CVE-2020-14343"}]},
        {"Target": "notifier/package-lock.json", "Vulnerabilities": [
            {"PkgName": "minimist", "VulnerabilityID": "CVE-2021-44906", "Locations": [{"StartLine": 21}]},
            {"PkgName": "left-pad", "VulnerabilityID": "CVE-0000-0000"}]},
        {"Target": "claimsdesk/routes_accounts.py", "Secrets": [{"RuleID": "generic", "StartLine": 11}]},
    ]},
}

MANIFEST = {"findings": [
    {"id": "A", "file": "claimsdesk/cache.py", "report_lines": [7],
     "tools": {"bandit": ["B324"], "semgrep": ["python.lang.security.insecure-hash-algorithms-md5.insecure-hash-algorithm-md5"]}},
    {"id": "B", "file": "tests/fixtures/sandbox.py", "report_lines": [3], "tools": {"gitleaks": ["generic-api-key"]}},
    {"id": "C", "file": "requirements.txt", "report_lines": [8],
     "tools": {"pip-audit": ["PYSEC-2021-142"], "trivy": ["CVE-2020-14343"]}},
    {"id": "D", "file": "notifier/package-lock.json", "report_lines": [21], "tools": {"trivy": ["CVE-2021-44906"]}},
    {"id": "E", "file": "claimsdesk/app.py", "report_lines": [1], "tools": {"bandit": ["B101"]}},
]}


@pytest.fixture
def scanners(monkeypatch):
    monkeypatch.setattr(scan, "_run", fake_run(OUTPUTS))
    monkeypatch.setattr(scan.shutil, "which", lambda tool: f"/bin/{tool}")


def test_parsers_normalise_reports(scanners):
    target = LAB / "target"
    assert scan.bandit(target, "bandit") == {("bandit", "claimsdesk/cache.py", 7, "B324")}
    assert scan.gitleaks(target, "gitleaks") == {("gitleaks", "tests/fixtures/sandbox.py", 3, "generic-api-key")}
    assert scan.pip_audit(target, "pip-audit") == {("pip-audit", "requirements.txt", 8, "PYSEC-2021-142")}
    assert scan.trivy(target, "trivy") == {
        ("trivy", "requirements.txt", 8, "CVE-2020-14343"),
        ("trivy", "notifier/package-lock.json", 21, "CVE-2021-44906"),
        ("trivy", "notifier/package-lock.json", 0, "CVE-0000-0000"),
        ("trivy", "claimsdesk/routes_accounts.py", 11, "generic"),
    }


def test_check_reports_both_directions(scanners, capsys):
    problems = scan.check(LAB / "target", MANIFEST)
    assert problems == [
        "bandit: listed but not reported: E B101",
        "trivy: not in the manifest: claimsdesk/routes_accounts.py:11 generic",
        "trivy: not in the manifest: notifier/package-lock.json:0 CVE-0000-0000",
    ]
    assert "semgrep: 1 reports, 0 unlabelled, 0 missing" in capsys.readouterr().out


def test_missing_scanners_are_skipped(monkeypatch, capsys):
    monkeypatch.setattr(scan.shutil, "which", lambda tool: None)
    monkeypatch.delenv("SEMGREP", raising=False)
    assert scan.check(LAB / "target", MANIFEST, only=["semgrep"]) == []
    assert "skip semgrep" in capsys.readouterr().out


def test_main_exit_codes(monkeypatch, capsys):
    monkeypatch.setattr(scan, "check", lambda target, manifest, only: [])
    assert scan.main([]) == 0
    monkeypatch.setattr(scan, "check", lambda target, manifest, only: ["x"])
    assert scan.main(["--only", "bandit"]) == 1
    assert "1 mismatches" in capsys.readouterr().out


def test_main_with_a_delta_scans_the_patched_copy(monkeypatch):
    seen = {}

    def check(target, manifest, only):
        seen["routes"] = (target / "claimsdesk" / "routes_claims.py").read_text(encoding="utf-8")
        seen["ids"] = {f["id"] for f in manifest["findings"]}
        return []

    monkeypatch.setattr(scan, "check", check)
    assert scan.main(["--delta", "pr-new-vuln"]) == 0
    assert "by_adjuster" in seen["routes"] and "SAST-101" in seen["ids"] and "SAST-001" in seen["ids"]
