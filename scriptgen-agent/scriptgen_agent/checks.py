"""Static checks of a generated script: what ``check_script`` runs. No browser, no compiler, no network.

| Code | Finding |
|---|---|
| ``SYNTAX`` | Python doesn't parse; Java or VB.NET blocks, brackets or strings don't balance |
| ``WRONG_FRAMEWORK`` | the script doesn't use the language's framework (Playwright, Selenium WebDriver) |
| ``NO_TEST`` | no test method (``def test_``, ``@Test``, ``<Test>``) |
| ``CLASS_NAME`` | Java / VB.NET: no class named like the file |
| ``MISSING_LOCATOR`` | an accessible name or region name the test case needs (in the script's release) is in no string |
| ``MISSING_EXPECTATION`` | an expected text, pattern or URL hash of the test case is not mentioned |
| ``BRITTLE_LOCATOR`` | a string uses an element id, ``data-testid`` or ``#id`` selector, which change between releases |
| ``FIXED_SLEEP`` | ``time.sleep``, ``wait_for_timeout``, ``Thread.sleep`` / ``Thread.Sleep`` |

The checks see that each expected result is *mentioned*; they don't prove it is *asserted*.
"""

from __future__ import annotations

import ast
import re
from typing import Any

FRAMEWORK = {
    "python": (r"from\s+playwright\.sync_api\s+import|import\s+playwright", "Playwright (playwright.sync_api)"),
    "java": (r"import\s+org\.openqa\.selenium\.", "Selenium WebDriver (org.openqa.selenium)"),
    "vbnet": (r"(?im)^\s*Imports\s+OpenQA\.Selenium\b", "Selenium WebDriver (Imports OpenQA.Selenium)"),
}
TEST_MARK = {"python": r"(?m)^\s*def\s+test_\w*\s*\(", "java": r"@Test\b", "vbnet": r"<Test(\(\))?>"}
SLEEPS = {
    "python": r"\btime\.sleep\s*\(|\bwait_for_timeout\s*\(",
    "java": r"\bThread\.sleep\s*\(",
    "vbnet": r"(?i)\bThread\.Sleep\s*\(",
}
JAVA_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "'": "'", "\\": "\\", "b": "\b", "f": "\f", "0": "\0"}


def _finding(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


# ------------------------------------------------------------------------------------------- string literals
def _python_strings(source: str) -> list[str]:
    tree = ast.parse(source)
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _java_scan(source: str) -> tuple[list[str], str]:
    """(string literals, code with strings, chars and comments blanked); raises ValueError on an open literal."""
    strings: list[str] = []
    code: list[str] = []
    i, n = 0, len(source)
    while i < n:
        c = source[i]
        if source.startswith("//", i):
            j = source.find("\n", i)
            i = n if j < 0 else j
        elif source.startswith("/*", i):
            j = source.find("*/", i + 2)
            if j < 0:
                raise ValueError("unterminated comment")
            i = j + 2
        elif c in "\"'":
            if source.startswith('"""', i):  # text block
                j = source.find('"""', i + 3)
                if j < 0:
                    raise ValueError("unterminated text block")
                strings.append(source[i + 3 : j])
                i = j + 3
                code.append('""')
                continue
            buf: list[str] = []
            i += 1
            while True:
                if i >= n or source[i] == "\n":
                    raise ValueError("unterminated string or char literal")
                ch = source[i]
                if ch == "\\" and i + 1 < n:
                    nxt = source[i + 1]
                    if nxt == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", source[i + 2 : i + 6]):
                        buf.append(chr(int(source[i + 2 : i + 6], 16)))
                        i += 6
                    else:
                        buf.append(JAVA_ESCAPES.get(nxt, nxt))
                        i += 2
                    continue
                if ch == c:
                    i += 1
                    break
                buf.append(ch)
                i += 1
            if c == '"':
                strings.append("".join(buf))
            code.append(c + c)
        else:
            code.append(c)
            i += 1
    return strings, "".join(code)


def _vb_scan(source: str) -> tuple[list[str], str]:
    """(string literals, code with strings and comments blanked); raises ValueError on an open string."""
    strings: list[str] = []
    lines: list[str] = []
    for raw in source.splitlines():
        out: list[str] = []
        i, n = 0, len(raw)
        while i < n:
            c = raw[i]
            if c == "'" or (raw[i:].upper().startswith("REM ") and not raw[:i].strip()):
                break
            if c == '"':
                buf: list[str] = []
                i += 1
                while True:
                    if i >= n:
                        raise ValueError("unterminated string")
                    if raw[i] == '"':
                        if raw[i + 1 : i + 2] == '"':
                            buf.append('"')
                            i += 2
                            continue
                        i += 1
                        break
                    buf.append(raw[i])
                    i += 1
                strings.append("".join(buf))
                out.append('""')
                if i < n and raw[i] in "cC":  # a Char literal: "x"c
                    i += 1
                continue
            out.append(c)
            i += 1
        lines.append("".join(out))
    return strings, "\n".join(lines)


def _balanced(code: str) -> str | None:
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    for ch in code:
        if ch in "([{":
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack[-1] != pairs[ch]:
                return f"unexpected '{ch}'"
            stack.pop()
    return f"unclosed '{stack[-1]}'" if stack else None


VB_BLOCKS = ("Namespace", "Class", "Module", "Sub", "Function", "If", "For", "While", "Try", "Using", "Select", "With")
VB_DECL = r"^\s*(?:<[^>]*>\s*)?(?:(?:Public|Private|Protected|Friend|Shared|Overrides|Overridable|Partial|Async|Static|NotInheritable|MustInherit)\s+)*"


def _vb_blocks(code: str) -> str | None:
    """Every Namespace/Class/Sub/Function/If/For/... block is closed, in order."""
    stack: list[str] = []
    for raw in code.splitlines():
        line = raw.strip()
        if not line:
            continue
        end = re.match(r"(?i)^End\s+(\w+)", line)
        if end:
            kind = end.group(1).capitalize()
            if not stack or stack[-1] != kind:
                return f"'End {kind}' without a matching '{kind}'"
            stack.pop()
            continue
        if re.match(r"(?i)^Next\b", line):
            if not stack or stack[-1] != "For":
                return "'Next' without 'For'"
            stack.pop()
            continue
        if re.match(r"(?i)^Loop\b", line) or re.match(r"(?i)^Wend\b", line):
            if not stack or stack[-1] != "While":
                return "'Loop' without 'Do' or 'While'"
            stack.pop()
            continue
        m = re.match(VB_DECL + r"(Namespace|Class|Module|Sub|Function)\b", line, re.I)
        if m and not re.search(r"(?i)\bDeclare\b", line):
            stack.append(m.group(1).capitalize())
        elif re.match(r"(?i)^If\b.*\bThen\s*$", line):
            stack.append("If")
        elif re.match(r"(?i)^(For|While|Try|Using|With)\b", line):
            stack.append(re.match(r"(?i)^(\w+)", line).group(1).capitalize())  # type: ignore[union-attr]
        elif re.match(r"(?i)^Do\b", line):
            stack.append("While")
        elif re.match(r"(?i)^Select\s+Case\b", line):
            stack.append("Select")
        if re.search(r"(?i)\b(Function|Sub)\s*\([^()]*\)(\s+As\s+[\w.()]+)?\s*$", line) and not m:
            stack.append(re.search(r"(?i)\b(Function|Sub)\s*\(", line).group(1).capitalize())  # type: ignore[union-attr]
    return f"'{stack[-1]}' is never closed" if stack else None


# ------------------------------------------------------------------------------------------- the check
def check(
    language: str,
    content: str,
    *,
    class_name: str,
    case: dict[str, Any],
    locators: dict[str, Any],
) -> dict[str, Any]:
    """Run every check; ``passed`` when there are no findings."""
    findings: list[dict[str, str]] = []
    strings: list[str] = []
    if language == "python":
        try:
            strings = _python_strings(content)
            compile(content, f"{class_name}.py", "exec")
        except SyntaxError as exc:
            findings.append(_finding("SYNTAX", f"line {exc.lineno}: {exc.msg}"))
    else:
        try:
            strings, code = _java_scan(content) if language == "java" else _vb_scan(content)
        except ValueError as exc:
            findings.append(_finding("SYNTAX", str(exc)))
        else:
            problem = _balanced(code) or (_vb_blocks(code) if language == "vbnet" else None)
            if problem:
                findings.append(_finding("SYNTAX", problem))
            pattern = r"\bclass\s+" if language == "java" else r"(?i)\bClass\s+"
            if not re.search(pattern + re.escape(class_name) + r"\b", code):
                findings.append(_finding("CLASS_NAME", f"no class named {class_name} (the file's name)"))
    regex, framework = FRAMEWORK[language]
    if not re.search(regex, content):
        findings.append(_finding("WRONG_FRAMEWORK", f"the script must use {framework}"))
    if not re.search(TEST_MARK[language], content):
        findings.append(_finding("NO_TEST", "no test method"))

    def in_strings(text: str) -> bool:
        return any(text in s for s in strings)

    regions = {r["area"]: r["name"] for r in locators["regions"]}
    needed = [e["recommended"]["scope"] for e in locators["elements"] if e["recommended"]["scope"]]
    needed += [regions[s["area"]] for s in case["steps"] if s["action"].startswith("expect_text") and s["area"] in regions]
    needed += [e["accessible_name"] for e in locators["elements"] if e["accessible_name"]]
    for name in dict.fromkeys(needed):
        if not in_strings(name):
            findings.append(_finding("MISSING_LOCATOR", f"no locator uses the name {name!r}"))
    for step in case["steps"]:
        wanted = step.get("text") or step.get("pattern") or step.get("hash")
        if step["action"].startswith("expect_") and wanted and not (wanted in content or in_strings(wanted)):
            findings.append(_finding("MISSING_EXPECTATION", f"step {step['n']}: {wanted!r} is not checked"))
    brittle: set[str] = set()
    for el in locators["elements"]:
        attrs = el["attributes"]
        for value in (el["key"], attrs.get("id"), attrs.get("testid")):
            if value and any(s == value or f"#{value}" in s for s in strings):
                brittle.add(value)
    if any("data-testid" in s for s in strings):
        brittle.add("data-testid")
    for value in sorted(brittle):
        findings.append(_finding("BRITTLE_LOCATOR", f"{value!r} changes between UI releases; locate by role and name"))
    if re.search(SLEEPS[language], content):
        findings.append(_finding("FIXED_SLEEP", "fixed sleeps make scripts slow and flaky; wait for a state instead"))
    return {
        "passed": not findings,
        "findings": findings,
        "lines": len(content.splitlines()),
        "checked": ["syntax", "framework", "test method", "class name", "locators", "expectations", "brittle", "sleeps"],
    }
