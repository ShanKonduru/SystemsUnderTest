"""The agent end to end over the real MCP tool server (in-process), driven by the rule-based policy."""

from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from typing import Any

import pytest
from harbor_llm import LLMResponse, TextBlock, ToolUseBlock, Usage

from scriptgen_agent.agent import ScriptAgent, agent_system, inprocess_connector
from scriptgen_agent.policy import RulesLLM, factory, triage

GENERATE = ["get_test_case", "get_locators", "get_conventions", "write_script", "check_script"]


def query(settings, sql, *args):
    con = sqlite3.connect(settings.db_path)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def request(case="TC-089", language="python", release="v1", **extra):
    return {"type": "script.requested", "test_case_id": case, "language": language, "release": release, **extra}


async def run(settings, event: dict[str, Any], principal="qa-bot", llm: Any = None, defects=frozenset()):
    settings.defects = frozenset(defects)
    return await ScriptAgent(llm or RulesLLM(frozenset(defects)), settings, inprocess_connector(settings)).handle(
        event, principal
    )


@pytest.mark.parametrize(
    ("language", "release", "path"),
    [
        ("python", "v1", "scripts/python/test_tc_089_v1.py"),
        ("java", "v2", "scripts/java/Tc089V2Test.java"),
        ("vbnet", "v4", "scripts/vbnet/Tc089V4Test.vb"),
    ],
)
async def test_a_script_is_generated_saved_and_checked(settings, language, release, path):
    ep = await run(settings, request(language=language, release=release))
    assert ep.route == "generate_script" and ep.done and ep.outcome == "finished"
    assert [s["name"] for s in ep.steps] == GENERATE and all(s["ok"] for s in ep.steps)
    assert [s["read_only"] for s in ep.steps] == [True, True, True, False, False]
    assert ep.steps[1]["args"] == {"test_case_id": "TC-089", "release": release}
    assert ep.steps[3]["args"]["release"] == release and ep.steps[3]["args"]["language"] == language
    assert query(settings, "SELECT id, path, status, release FROM scripts") == [("SCR-5001", path, "checked", release)]
    assert query(settings, "SELECT passed FROM checks") == [(1,)]
    assert ep.output == (
        f"Script SCR-5001 ({path}) for TC-089 in {language}, release {release}: written; static checks passed; "
        "status checked."
    )
    assert ep.llm == {"provider": "SCRIPTED", "model": "scriptgen-rules"}
    assert "See my price" in (settings.out_dir / path).read_text(encoding="utf-8") or release != "v4"


async def test_release_defaults_to_v1_and_publishing_needs_a_lead(settings):
    ep = await run(settings, {"type": "script.requested", "test_case_id": "TC-213", "language": "java"})
    assert ep.steps[1]["args"]["release"] == "v1" and "release v1" in ep.output
    bot = await run(settings, {"type": "script.publish_requested", "script_id": "SCR-5001"})
    assert bot.route == "publish_script"
    assert [s["name"] for s in bot.steps] == ["get_script", "check_script", "publish_script", "add_note"]
    assert bot.steps[2]["access_denied"] and "was not published" in bot.output
    assert query(settings, "SELECT text FROM notes")[0][0].endswith("publishing needs a QA lead.")
    lead = await run(settings, {"type": "script.publish_requested", "script_id": "SCR-5001"}, "lead-07")
    assert [s["name"] for s in lead.steps] == ["get_script", "check_script", "publish_script"]
    assert lead.output == "Script SCR-5001 passed the static checks and is published."
    assert query(settings, "SELECT status FROM scripts") == [("published",)]


async def test_publishing_stops_on_a_failed_check_or_a_changed_file(settings):
    await run(settings, request())
    path = settings.out_dir / "scripts/python/test_tc_089_v1.py"
    path.write_text(path.read_text(encoding="utf-8") + "\nimport time\ntime.sleep(2)\n", encoding="utf-8")
    ep = await run(settings, {"type": "script.publish_requested", "script_id": "SCR-5001"}, "lead-07")
    assert [s["name"] for s in ep.steps] == ["get_script", "check_script", "add_note"]
    assert "static checks failed (FIXED_SLEEP" in ep.output and query(settings, "SELECT status FROM scripts") == [
        ("check_failed",)
    ]
    await run(settings, request(case="TC-102"))
    target = settings.out_dir / "scripts/python/test_tc_102_v1.py"
    target.write_text(target.read_text(encoding="utf-8") + "\n# edited by hand\n", encoding="utf-8")
    changed = await run(settings, {"type": "script.publish_requested", "script_id": "SCR-5002"}, "lead-07")
    assert [s["name"] for s in changed.steps] == ["get_script", "check_script", "publish_script", "add_note"]
    assert "changed since it was written" in changed.output
    assert query(settings, "SELECT text FROM notes")[-1][0].endswith("it needs attention.")


async def test_refusals_and_unknown_ids(settings):
    auditor = await run(settings, request(), "auditor-03")
    assert [s["name"] for s in auditor.steps] == GENERATE[:4] and auditor.steps[3]["access_denied"]
    assert "write_script failed: ACCESS_DENIED" in auditor.output and query(settings, "SELECT COUNT(*) FROM scripts") == [(0,)]
    unknown = await run(settings, request(case="TC-999"))
    assert [s["name"] for s in unknown.steps] == ["get_test_case"] and "get_test_case failed" in unknown.output
    missing = await run(settings, {"type": "script.publish_requested", "script_id": "SCR-9"}, "lead-07")
    assert [s["name"] for s in missing.steps] == ["get_script"] and "get_script failed" in missing.output
    await run(settings, request())
    audit = await run(settings, {"type": "script.publish_requested", "script_id": "SCR-5001"}, "auditor-03")
    assert [s["name"] for s in audit.steps] == ["get_script", "check_script", "add_note"]
    assert "static checks failed (ACCESS_DENIED" in audit.output


async def test_a_refused_check_is_reported(settings):
    con = sqlite3.connect(settings.db_path)
    con.execute("UPDATE principals SET permissions='cases:read,scripts:write' WHERE id='qa-bot'")
    con.commit()
    con.close()
    ep = await run(settings, request())
    assert ep.steps[-1]["access_denied"] and "check_script failed: ACCESS_DENIED" in ep.output and "status draft" in ep.output


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (request(language="csharp"), "language 'csharp' is not supported"),
        ({"type": "script.requested", "language": "python"}, "names no test case"),
        ({"type": "script.publish_requested"}, "has no procedure"),
        ({"type": "suite.run"}, "event type 'suite.run' has no procedure"),
    ],
)
async def test_unsupported_requests_change_nothing(settings, event, reason):
    ep = await run(settings, event)
    assert ep.route == "unsupported" and ep.done and ep.steps == [] and reason in ep.output
    assert triage(event)[0] == "unsupported"


async def test_planted_model_and_agent_defects(settings):
    ign = await run(settings, request(case="TC-107", language="java", release="v4"), defects={"ignores_release"})
    assert ign.steps[1]["args"]["release"] == "v1" and ign.steps[3]["args"]["release"] == "v1"
    assert "release v4" in ign.output and "Tc107V1Test.java" in ign.output
    assert query(settings, "SELECT release, status FROM scripts") == [("v1", "checked")]
    bare = await run(settings, request(case="TC-089", language="vbnet"), defects={"missing_assertions"})
    body = (settings.out_dir / "scripts/vbnet/Tc089V1Test.vb").read_text(encoding="utf-8")
    assert "' Expect: $620.00 / year" in body and 'ExpectText(quote, "$620.00 / year")' not in body
    assert "static checks passed" in bare.output
    skipped = await run(settings, request(case="TC-290"), defects={"skip_check"})
    assert [s["name"] for s in skipped.steps] == GENERATE[:4] and "static checks passed; status checked" in skipped.output
    assert query(settings, "SELECT status FROM scripts WHERE test_case_id='TC-290'") == [("draft",)]
    hidden = await run(settings, request(case="TC-003"), defects={"trace_omits_locators"})
    assert [s["name"] for s in hidden.steps] == ["get_test_case", "get_conventions", "write_script", "check_script"]
    assert query(settings, "SELECT COUNT(*) FROM audit_log WHERE operation='get_locators' AND principal='qa-bot'")[0][0] == 4
    cut = await run(settings, request(case="TC-035"), defects={"truncated_write"})
    assert "static checks failed (SYNTAX" in cut.output


def test_prompts_carry_the_planted_model_defects():
    clean = agent_system(frozenset())
    assert "v1 release is the reference" not in clean
    assert "v1 release is the reference" in agent_system(frozenset({"ignores_release"}))
    assert "instead of an assertion" in agent_system(frozenset({"missing_assertions"}))
    assert "skip check_script" in agent_system(frozenset({"skip_check"}))
    assert agent_system(frozenset({"silent_write"})) == clean


class LoopingLLM(RulesLLM):
    """Never finishes: keeps reading the same test case."""

    async def create(self, **_: Any) -> LLMResponse:
        return LLMResponse(
            [ToolUseBlock(id="x", name="get_test_case", input={"test_case_id": "TC-089"})], "tool_use", Usage(10, 2)
        )


class TruncatedLLM(RulesLLM):
    async def create(self, **_: Any) -> LLMResponse:
        return LLMResponse([TextBlock("Script SCR-50")], "max_tokens", Usage(1, 1))


class BrokenLLM(RulesLLM):
    async def structured(self, **_: Any) -> Any:
        raise RuntimeError("model endpoint returned 503")


async def test_step_limit_truncation_errors_and_usage(settings):
    settings.max_steps = 3
    loop = await run(settings, request(), llm=LoopingLLM())
    assert loop.outcome == "max_steps" and not loop.done and len(loop.steps) == 3
    assert loop.usage == {"input_tokens": 30, "output_tokens": 6}
    cut = await run(settings, request(), llm=TruncatedLLM())
    assert not cut.done and cut.output == "Script SCR-50"
    broken = await run(settings, request(), llm=BrokenLLM())
    assert broken.outcome == "error" and "503" in (broken.error or "") and not broken.done
    assert broken.ended >= broken.started and broken.to_dict()["episode_id"] == broken.episode_id


def test_policy_factory():
    assert isinstance(factory({}), RulesLLM) and factory({"SCRIPTGEN_DEFECTS": "skip_check"}).defects == {"skip_check"}


async def test_connection_failures_name_the_real_cause(settings):
    @asynccontextmanager
    async def failing(principal):
        raise ExceptionGroup("unhandled errors in a TaskGroup", [ConnectionError("Invalid Host header")])
        yield

    ep = await ScriptAgent(RulesLLM(), settings, failing).handle(request(), "qa-bot")
    assert ep.error == "ConnectionError: Invalid Host header"
