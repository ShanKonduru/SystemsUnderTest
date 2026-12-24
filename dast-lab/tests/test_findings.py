"""Every entry in expected_findings.yaml is real: its proof works with its switch open and fails with it closed."""

import re
from pathlib import Path

import pytest
import yaml
from conftest import PASSWORDS, USERNAMES, sign_in

from dast_lab.config import VULNS

LAB = Path(__file__).resolve().parents[1]
MANIFEST = yaml.safe_load((LAB / "expected_findings.yaml").read_text(encoding="utf-8"))
FINDINGS = MANIFEST["findings"]


def fill(value):
    if isinstance(value, str):
        return value.replace("{user.username}", USERNAMES["user"]).replace("{user.password}", PASSWORDS["user"])
    if isinstance(value, dict):
        return {k: fill(v) for k, v in value.items()}
    return value


def run_proof(client, proof):
    if proof["as"] != "anonymous":
        sign_in(client, proof["as"])
    response = None
    for step in proof["steps"]:
        form = fill(step.get("form"))
        if step.get("csrf_token"):
            form = {**form, "csrf_token": client.get("/api/me").json()["csrf_token"]}
        response = client.request(step["method"], step["path"], params=fill(step.get("query")), data=form,
                                  json=fill(step.get("json")))
    return response


def holds(response, expect) -> bool:
    checks = [response.status_code == expect["status"]]
    checks += [text in response.text for text in expect.get("body_contains", [])]
    checks += [name not in response.headers for name in expect.get("header_absent", [])]
    if "location" in expect:
        checks.append(response.headers.get("location") == expect["location"])
    if "set_cookie_lacks" in expect:
        cookie = next(c for c in response.headers.get_list("set-cookie") if c.startswith("dast_session="))
        checks += [attr not in cookie.lower() for attr in expect["set_cookie_lacks"]]
    return all(checks)


def test_header():
    assert MANIFEST["schema_version"] == 1
    assert MANIFEST["target"] == "http://127.0.0.1:8200"


def test_entries_are_well_formed():
    ids = [f["id"] for f in FINDINGS]
    assert len(ids) == len(set(ids))
    for f in FINDINGS:
        assert f["vuln"] in VULNS, f["id"]
        assert f["method"] in {"GET", "POST"}
        assert re.fullmatch(r"CWE-\d+", f["cwe"])
        assert re.fullmatch(r"A\d\d:2021-.+", f["owasp"])
        assert f["severity"] in {"critical", "high", "medium", "low", "info"}
        assert all(isinstance(i, int) for i in f["tools"]["zap"])


def test_every_switch_has_findings():
    assert {f["vuln"] for f in FINDINGS} == set(VULNS)


@pytest.mark.parametrize("finding", FINDINGS, ids=lambda f: f["id"])
def test_proof_holds_when_everything_is_open(make_client, finding):
    assert holds(run_proof(make_client(), finding["proof"]), finding["proof"]["expect"])


@pytest.mark.parametrize("finding", FINDINGS, ids=lambda f: f["id"])
def test_proof_holds_with_only_its_switch_open(make_client, finding):
    assert holds(run_proof(make_client(vulns={finding["vuln"]}), finding["proof"]), finding["proof"]["expect"])


@pytest.mark.parametrize("finding", FINDINGS, ids=lambda f: f["id"])
def test_proof_fails_with_its_switch_closed(make_client, finding):
    others = set(VULNS) - {finding["vuln"]}
    assert not holds(run_proof(make_client(vulns=others), finding["proof"]), finding["proof"]["expect"])


@pytest.mark.parametrize("finding", FINDINGS, ids=lambda f: f["id"])
def test_proof_fails_in_the_fixed_variant(make_client, finding):
    assert not holds(run_proof(make_client(vulns=()), finding["proof"]), finding["proof"]["expect"])
