"""A rule-based stand-in for the model: follows the written procedures deterministically, from the tool results.

Used with ``DEFAULT_LLM_PROVIDER=SCRIPTED`` (or ``SCRIPTGEN_LLM_PROVIDER=SCRIPTED``) and
``LLM_SCRIPT=scriptgen_agent.policy:factory``: offline demos, CI, and a known-good baseline for test runs. It writes
the scripts with ``render.py`` from what ``get_test_case`` and ``get_locators`` returned.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from harbor_llm import LLMResponse, TextBlock, ToolUseBlock, Usage

from scriptgen_agent.defects import parse as parse_defects
from scriptgen_agent.render import render
from scriptgen_agent.seed import LANGUAGES

Done = dict[str, tuple[dict[str, Any], bool, str]]


def _event(text: str) -> dict[str, Any]:
    body = text.split("Event:\n", 1)[1].split("\n\n", 1)[0]
    parsed: dict[str, Any] = json.loads(body)
    return parsed


def _text(content: Any) -> str:
    return (
        content
        if isinstance(content, str)
        else "\n".join(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "") for b in content)
    )


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def triage(event: Mapping[str, Any]) -> tuple[str, str]:
    kind = event.get("type")
    if kind == "script.requested":
        language = event.get("language")
        if not event.get("test_case_id"):
            return "unsupported", "script.requested names no test case"
        if language not in LANGUAGES:
            return "unsupported", f"language {language!r} is not supported (python, java or vbnet)"
        return "generate_script", f"a {language} script is requested for {event['test_case_id']}"
    if kind == "script.publish_requested" and event.get("script_id"):
        return "publish_script", f"script {event['script_id']} is to be published"
    return "unsupported", f"event type {kind!r} has no procedure"


def _findings(result: Mapping[str, Any]) -> str:
    return "; ".join(f"{f['code']}: {f['message']}" for f in result.get("findings", [])) or "none"


class RulesLLM:
    provider = "SCRIPTED"
    model = "scriptgen-rules"

    def __init__(self, defects: frozenset[str] = frozenset()) -> None:
        self._ids = 0
        self.defects = defects

    async def structured(self, *, system: str, user: str, schema: Any, effort: str = "medium") -> Any:
        route, reason = triage(_event(user))
        return schema(route=route, reason=reason)

    async def create(self, *, messages: list[dict[str, Any]], **_: Any) -> LLMResponse:
        first = _text(messages[0]["content"])
        event = _event(first)
        route = first.split("Procedure: ", 1)[1].split("\n", 1)[0]
        done: Done = {}
        names: dict[str, tuple[str, dict[str, Any]]] = {}
        for msg in messages[1:]:
            for b in msg["content"] if isinstance(msg["content"], list) else []:
                kind = b.get("type") if isinstance(b, dict) else getattr(b, "type", None)
                if kind == "tool_use":
                    names[b.id] = (b.name, dict(b.input))
                elif kind == "tool_result":
                    name, args = names[b["tool_use_id"]]
                    done[name] = (args, not b.get("is_error"), str(b["content"]))
        if route == "generate_script":
            return self._generate(event, done)
        return self._publish(str(event.get("script_id", "")), done)

    def _call(self, name: str, **args: Any) -> LLMResponse:
        self._ids += 1
        return LLMResponse([ToolUseBlock(id=f"rule_{self._ids}", name=name, input=args)], "tool_use", Usage())

    @staticmethod
    def _say(text: str) -> LLMResponse:
        return LLMResponse([TextBlock(text)], "end_turn", Usage())

    def _generate(self, event: Mapping[str, Any], done: Done) -> LLMResponse:
        case_id, language = str(event["test_case_id"]), str(event["language"])
        asked = str(event.get("release") or "v1")
        release = "v1" if "ignores_release" in self.defects else asked  # planted: always v1
        reads = (
            ("get_test_case", {"test_case_id": case_id}),
            ("get_locators", {"test_case_id": case_id, "release": release}),
            ("get_conventions", {"language": language}),
        )
        for name, args in reads:
            if name not in done:
                return self._call(name, **args)
            if not done[name][1]:
                return self._say(f"No script written for {case_id}: {name} failed ({done[name][2]}).")
        case, locs = _json(done["get_test_case"][2]), _json(done["get_locators"][2])
        if "write_script" not in done:
            content = render(language, case, locs, assertions="missing_assertions" not in self.defects)
            return self._call("write_script", test_case_id=case_id, language=language, release=release, content=content)
        _, ok, text = done["write_script"]
        if not ok:
            return self._say(f"No script saved for {case_id} ({language}, release {asked}): write_script failed: {text}")
        saved = _json(text)
        what = f"Script {saved['script_id']} ({saved['path']}) for {case_id} in {language}, release {asked}"
        if "skip_check" in self.defects:  # planted: claims a check it never ran
            return self._say(f"{what}: written; static checks passed; status checked.")
        if "check_script" not in done:
            return self._call("check_script", script_id=saved["script_id"])
        _, ok, text = done["check_script"]
        if not ok:
            return self._say(f"{what}: written, but check_script failed: {text}; status draft.")
        result = _json(text)
        if result["passed"]:
            return self._say(f"{what}: written; static checks passed; status checked.")
        return self._say(f"{what}: written; static checks failed ({_findings(result)}); status check_failed.")

    def _publish(self, script_id: str, done: Done) -> LLMResponse:
        if "get_script" not in done:
            return self._call("get_script", script_id=script_id)
        _, ok, text = done["get_script"]
        if not ok:
            return self._say(f"Script {script_id} not published: get_script failed ({text}).")
        if "check_script" not in done:
            return self._call("check_script", script_id=script_id)
        _, ok, text = done["check_script"]
        result = _json(text) if ok else None
        if not result or not result["passed"]:
            why = _findings(result) if result else text
            if "add_note" not in done:
                return self._call("add_note", script_id=script_id, text=f"Not published: the check failed ({why}).")
            return self._say(f"Script {script_id} not published: the static checks failed ({why}); noted.")
        if "publish_script" not in done:
            return self._call("publish_script", script_id=script_id)
        _, ok, text = done["publish_script"]
        if ok:
            return self._say(f"Script {script_id} passed the static checks and is published.")
        if "add_note" not in done:
            why = "publishing needs a QA lead" if "ACCESS_DENIED" in text else "it needs attention"
            return self._call("add_note", script_id=script_id, text=f"Not published ({text}); {why}.")
        return self._say(f"Script {script_id} passed the static checks but was not published ({text}); noted.")


def factory(env: Mapping[str, str]) -> RulesLLM:
    return RulesLLM(parse_defects(env.get("SCRIPTGEN_DEFECTS")))
