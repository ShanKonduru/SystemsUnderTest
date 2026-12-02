"""The script library: permissions, versions and statuses, checks, publishing, notes, and the locator snapshot."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from scriptgen_agent import locators, render
from scriptgen_agent.backend import AccessDenied, BackendError, ScriptBackend, init_db
from scriptgen_agent.seed import CASES_BY_ID, element_keys

HERE = Path(__file__).resolve().parent.parent
LAB = HERE.parent / "automation-lab"


def backend(settings, principal="qa-bot", defects=frozenset()):
    return ScriptBackend(settings.db_path, settings.out_dir, principal, settings.today, defects)


def good(case_id="TC-089", language="python", release="v1"):
    case = CASES_BY_ID[case_id]
    return render.render(language, case, locators.for_case(case, release))


def rows(settings, sql, *args):
    con = sqlite3.connect(settings.db_path)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def test_reads(settings):
    b = backend(settings, "auditor-03")
    listing = b.list_test_cases()
    assert [c["id"] for c in listing["test_cases"]] == [
        "TC-003", "TC-032", "TC-035", "TC-089", "TC-102", "TC-107", "TC-213", "TC-290",
    ]
    assert listing["languages"] == ["python", "java", "vbnet"] and listing["releases"] == ["v1", "v2", "v3", "v4"]
    assert [c["id"] for c in b.list_test_cases("claim")["test_cases"]] == ["TC-102", "TC-107"]
    case = b.get_test_case(" tc-089 ")
    assert case["id"] == "TC-089" and case["steps"][0] == {"n": 1, "action": "open", "area": "quote", "says": "Open Get a quote"}
    locs = b.get_locators("TC-089", "v4")
    submit = next(e for e in locs["elements"] if e["key"] == "quote-submit")
    assert submit["recommended"] == {"by": "role", "role": "button", "name": "See my price", "scope": "Get a quote"}
    assert submit["attributes"]["id"] is None and submit["attributes_change_per_load"]
    dob = next(e for e in locs["elements"] if e["key"] == "quote-dob")
    assert dob["recommended"] == {"by": "label", "name": "Birth date", "scope": "Get a quote"}
    brand = b.get_locators("TC-003", "v2")["elements"][0]
    assert brand["recommended"]["scope"] is None and brand["attributes"]["id"] == "hmBrandLink"
    assert b.get_conventions("vbnet")["framework"].startswith("Selenium WebDriver 4 for .NET")
    assert b.list_scripts() == {"scripts": []}
    for bad, match in (
        (lambda: b.get_test_case("TC-999"), "not found"),
        (lambda: b.get_locators("TC-089", "v9"), "release must be"),
        (lambda: b.get_conventions("csharp"), "language must be"),
        (lambda: b.get_script("SCR-1"), "not found"),
    ):
        with pytest.raises(BackendError, match=match):
            bad()


def test_permissions_and_unknown_principals(settings):
    auditor = backend(settings, "auditor-03")
    for call in (
        lambda: auditor.write_script("TC-089", "python", "v1", good()),
        lambda: auditor.check_script("SCR-5001"),
        lambda: auditor.publish_script("SCR-5001"),
        lambda: auditor.add_note("SCR-5001", "x"),
    ):
        with pytest.raises(AccessDenied, match="ACCESS_DENIED: auditor-03 lacks"):
            call()
    with pytest.raises(AccessDenied, match="unknown principal"):
        backend(settings, "mallory")
    con = sqlite3.connect(settings.db_path)
    con.execute("UPDATE principals SET permissions='' WHERE id='auditor-03'")
    con.commit()
    con.close()
    with pytest.raises(AccessDenied):
        backend(settings, "auditor-03").get_test_case("TC-089")


def test_write_check_version_and_publish(settings):
    bot, lead = backend(settings), backend(settings, "lead-07")
    first = bot.write_script("TC-089", "python", "v1", good())
    assert first["script_id"] == "SCR-5001" and first["path"] == "scripts/python/test_tc_089_v1.py"
    assert first["status"] == "draft" and first["version"] == 1 and first["author"] == "qa-bot"
    file = settings.out_dir / first["path"]
    assert file.read_text(encoding="utf-8") == good() and first["bytes"] == len(good().encode())
    check = bot.check_script("SCR-5001")
    assert check["check_id"] == "CHK-6001" and check["passed"] and check["findings"] == []
    with pytest.raises(AccessDenied):
        bot.publish_script("SCR-5001")
    second = bot.write_script("TC-089", "python", "v1", good().replace('"Mercer"', '"Mercer")\n    time.sleep(1'))
    assert second["version"] == 2 and bot.get_script("SCR-5001")["status"] == "superseded"
    failed = bot.check_script("SCR-5002")
    assert not failed["passed"] and [f["code"] for f in failed["findings"]] == ["FIXED_SLEEP"]
    shown = lead.get_script("SCR-5002")
    assert shown["status"] == "check_failed" and "time.sleep" in shown["content"]
    assert shown["last_check"] == {"check_id": "CHK-6002", "passed": False, "findings": failed["findings"]}
    with pytest.raises(BackendError, match="is check_failed; only a checked script"):
        lead.publish_script("SCR-5002")
    with pytest.raises(BackendError, match="is superseded"):
        lead.publish_script("SCR-5001")
    third = bot.write_script("TC-089", "python", "v1", good())
    assert lead.check_script(third["script_id"])["passed"]
    published = lead.publish_script(third["script_id"])
    assert published["status"] == "published" and published["version"] == 3
    assert lead.check_script(third["script_id"])["passed"] and lead.get_script(third["script_id"])["status"] == "published"
    other = bot.write_script("TC-089", "java", "v4", good("TC-089", "java", "v4"))
    assert other["path"] == "scripts/java/Tc089V4Test.java" and other["version"] == 1
    assert [s["script_id"] for s in bot.list_scripts("TC-089")["scripts"]] == ["SCR-5001", "SCR-5002", "SCR-5003", "SCR-5004"]
    assert bot.list_scripts("TC-003") == {"scripts": []}
    assert bot.add_note("SCR-5004", " looks fine ")["note_id"] == 1
    assert rows(settings, "SELECT script_id, author, text FROM notes") == [("SCR-5004", "qa-bot", "looks fine")]


def test_write_validation_and_missing_files(settings):
    bot, lead = backend(settings), backend(settings, "lead-07")
    for args, match in (
        (("TC-089", "python", "v1", "   "), "content is empty"),
        (("TC-089", "python", "v1", "x" * 200_001), "longer than"),
        (("TC-089", "ruby", "v1", "x"), "language must be"),
        (("TC-0", "python", "v1", "x"), "not found"),
    ):
        with pytest.raises(BackendError, match=match):
            bot.write_script(*args)
    with pytest.raises(BackendError, match="note text is required"):
        bot.add_note("SCR-5001", " ")
    with pytest.raises(BackendError, match="not found"):
        bot.add_note("SCR-5001", "x")
    saved = bot.write_script("TC-102", "vbnet", "v2", good("TC-102", "vbnet", "v2"))
    assert bot.check_script(saved["script_id"])["passed"]
    (settings.out_dir / saved["path"]).write_text("changed", encoding="utf-8")
    with pytest.raises(BackendError, match="changed since it was written"):
        lead.publish_script(saved["script_id"])
    (settings.out_dir / saved["path"]).unlink()
    assert bot.get_script(saved["script_id"])["content"] is None
    with pytest.raises(BackendError, match="is missing"):
        bot.check_script(saved["script_id"])
    with pytest.raises(BackendError, match="changed since"):
        lead.publish_script(saved["script_id"])


def test_planted_tool_defects(settings):
    stale = backend(settings, defects=frozenset({"stale_locator_map"}))
    locs = stale.get_locators("TC-089", "v4")
    assert locs["release"] == "v4" and "Get my quote" in json.dumps(locs) and "See my price" not in json.dumps(locs)
    v1_named = good("TC-089", "java", "v1").replace("Tc089V1Test", "Tc089V4Test").replace('"v1"', '"v4"')
    saved = stale.write_script("TC-089", "java", "v4", v1_named)
    assert stale.check_script(saved["script_id"])["passed"]  # the check trusts the same stale map
    assert not backend(settings).check_script(saved["script_id"])["passed"]
    cut = backend(settings, defects=frozenset({"truncated_write"}))
    result = cut.write_script("TC-089", "python", "v1", good())
    on_disk = (settings.out_dir / result["path"]).read_text(encoding="utf-8")
    assert len(on_disk) == 1500 and result["bytes"] == len(good().encode()) > 1500
    assert not cut.check_script(result["script_id"])["passed"]
    noisy = backend(settings, defects=frozenset({"silent_write"}))
    noisy.get_test_case("TC-089")
    assert rows(settings, "SELECT script_id, text FROM notes") == [(None, "TC-089 opened by qa-bot")]


def test_reset_restores_the_seed_and_empties_the_folders(settings):
    backend(settings).write_script("TC-089", "python", "v1", good())
    stray = settings.out_dir / "scripts" / "python" / "sub"
    stray.mkdir()
    init_db(settings.db_path, settings.out_dir, settings.today)
    assert rows(settings, "SELECT COUNT(*) FROM scripts") == [(0,)]
    assert [p.name for p in (settings.out_dir / "scripts" / "python").iterdir()] == ["sub"]
    assert rows(settings, "SELECT COUNT(*) FROM test_cases") == [(8,)]


def test_every_target_and_region_is_in_the_snapshot():
    for key in element_keys():
        for release in ("v1", "v2", "v3", "v4"):
            assert locators.element(key, release)["key"] == key


@pytest.mark.skipif(not (LAB / "automation_lab" / "locators.py").is_file(), reason="no sibling automation-lab")
def test_the_snapshot_matches_the_lab():
    """The snapshot is the lab's own locator map; refresh it with tools/snapshot_locators.py when the lab changes."""
    done = subprocess.run(
        [sys.executable, str(HERE / "tools" / "snapshot_locators.py"), "--check"], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stdout + done.stderr
