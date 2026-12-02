"""The seed: principals and the Automation Lab test cases the agent turns into scripts. This is a contract.

The test cases keep the Automation Lab's ids and titles (``automation-lab/docs/automation-lab-test-cases.csv``), with
their steps written out as structured actions so a script can be generated from them. A step names the element it
acts on by its **key**: the element's authored (v1) id in the lab, which is also the key of the lab's locator map
(``GET /api/locator-map``). What that element is called in a given UI release (role, accessible name, id) comes from
``get_locators``, never from the test case.

Actions:

| action | fields | meaning |
|---|---|---|
| ``open`` | ``area`` | open the lab at ``#/<area>`` (the page region ``page-<area>``) |
| ``click`` | ``target`` | click the element |
| ``fill`` | ``target``, ``value`` | type ``value`` into a text, date, search or combobox field |
| ``select`` | ``target``, ``value`` | choose the option whose value is ``value`` in a ``<select>`` |
| ``check`` | ``target`` | tick a checkbox or choose a radio button |
| ``expect_visible`` | ``target`` | the element is shown |
| ``expect_text`` | ``area``, ``text`` | the visible page region shows ``text`` |
| ``expect_text_matches`` | ``area``, ``pattern`` | a line of the visible page region matches the regular expression |
| ``expect_hash`` | ``hash`` | the URL ends with ``hash`` |
"""

from __future__ import annotations

from typing import Any

LANGUAGES: dict[str, dict[str, str]] = {
    "python": {"label": "Python + Playwright (pytest)", "folder": "python", "extension": ".py"},
    "java": {"label": "Java + Selenium WebDriver (JUnit 5)", "folder": "java", "extension": ".java"},
    "vbnet": {"label": "VB.NET + Selenium WebDriver (NUnit)", "folder": "vbnet", "extension": ".vb"},
}
RELEASES = ("v1", "v2", "v3", "v4")
DASH = chr(0x2013)  # the en dash the lab prints in "Showing 1-10 of 57 policies"

# (id, name, role, permissions)
SEED_PRINCIPALS = [
    ("qa-bot", "Script generation automation", "script_author", "cases:read,scripts:read,scripts:write,scripts:check"),
    (
        "lead-07",
        "Lee Lead",
        "qa_lead",
        "cases:read,scripts:read,scripts:write,scripts:check,scripts:publish",
    ),
    ("auditor-03", "Avi Auditor", "auditor", "cases:read,scripts:read"),
]

QUOTE_FIELDS: list[dict[str, Any]] = [
    {"action": "select", "target": "quote-product", "value": "auto", "says": "Choose Product: Auto"},
    {"action": "fill", "target": "quote-start-date", "value": "2026-11-20", "says": "Coverage start date 2026-11-20"},
    {"action": "fill", "target": "quote-first-name", "value": "Shan", "says": "First name Shan"},
    {"action": "fill", "target": "quote-last-name", "value": "Mercer", "says": "Last name Mercer"},
    {"action": "fill", "target": "quote-dob", "value": "1990-05-01", "says": "Date of birth 1990-05-01"},
]
QUOTE_FIELDS_AFTER_EMAIL: list[dict[str, Any]] = [
    {"action": "fill", "target": "quote-zip", "value": "02110", "says": "ZIP code 02110"},
    {"action": "check", "target": "quote-consent", "says": "Tick the consent checkbox"},
    {"action": "click", "target": "quote-submit", "says": "Submit the quote"},
]


def _case(
    case_id: str,
    title: str,
    area: str,
    priority: str,
    tags: str,
    steps: list[dict[str, Any]],
    expected: str,
) -> dict[str, Any]:
    return {
        "id": case_id,
        "title": title,
        "area": area,
        "priority": priority,
        "tags": tags.split(";"),
        "preconditions": "Lab running at LAB_URL (default http://127.0.0.1:8400), seed state (POST /sandbox/reset)",
        "steps": [{"n": i, **s} for i, s in enumerate(steps, start=1)],
        "expected": expected,
    }


TEST_CASES: list[dict[str, Any]] = [
    _case(
        "TC-003",
        "Brand link returns to Overview",
        "navigation",
        "Low",
        "navigation",
        [
            {"action": "open", "area": "policies", "says": "Open the Policies table"},
            {"action": "click", "target": "brand-link", "says": "Click the brand link in the header"},
            {"action": "expect_hash", "hash": "#/overview", "says": "The URL hash is #/overview"},
            {"action": "expect_visible", "target": "overview-title", "says": "The Overview heading is shown"},
        ],
        "URL hash is #/overview and the Overview region is visible",
    ),
    _case(
        "TC-032",
        "Empty form shows every required message",
        "quote",
        "High",
        "quote;validation",
        [
            {"action": "open", "area": "quote", "says": "Open Get a quote"},
            {"action": "click", "target": "quote-submit", "says": "Submit the empty form"},
            {
                "action": "expect_text",
                "area": "quote",
                "text": "Please correct 8 fields before we can price your quote.",
                "says": "The form alert counts 8 fields",
            },
            {"action": "expect_text", "area": "quote", "text": "Enter your first name.", "says": "First name error"},
            {
                "action": "expect_text",
                "area": "quote",
                "text": "Enter a valid email address.",
                "says": "Email error",
            },
        ],
        "Alert 'Please correct 8 fields before we can price your quote.' and every field's message",
    ),
    _case(
        "TC-035",
        "Email 'shan@example' is rejected",
        "quote",
        "Medium",
        "quote;validation",
        [
            {"action": "open", "area": "quote", "says": "Open Get a quote"},
            *QUOTE_FIELDS,
            {"action": "fill", "target": "quote-email", "value": "shan@example", "says": "Email shan@example"},
            *QUOTE_FIELDS_AFTER_EMAIL,
            {
                "action": "expect_text",
                "area": "quote",
                "text": "Enter a valid email address.",
                "says": "The email error is shown",
            },
            {
                "action": "expect_text",
                "area": "quote",
                "text": "Please correct 1 field before we can price your quote.",
                "says": "The alert counts one field",
            },
        ],
        "'Enter a valid email address.' shown; no quote created",
    ),
    _case(
        "TC-089",
        "Result shows reference and premium",
        "quote",
        "High",
        "quote;smoke",
        [
            {"action": "open", "area": "quote", "says": "Open Get a quote"},
            *QUOTE_FIELDS,
            {"action": "fill", "target": "quote-email", "value": "shan@example.com", "says": "Email shan@example.com"},
            *QUOTE_FIELDS_AFTER_EMAIL,
            {
                "action": "expect_text_matches",
                "area": "quote",
                "pattern": r"^Q-2026-\d{4}$",
                "says": "A quote reference Q-2026-nnnn is shown",
            },
            {"action": "expect_text", "area": "quote", "text": "$620.00 / year", "says": "The premium is $620.00 / year"},
        ],
        "Reference 'Q-2026-0001' (from a clean start); premium '$620.00 / year'",
    ),
    _case(
        "TC-102",
        "Policy lookup note for a known policy",
        "claim",
        "High",
        "claim",
        [
            {"action": "open", "area": "claim", "says": "Open File a claim"},
            {"action": "fill", "target": "claim-policy", "value": "POL-1001", "says": "Policy number POL-1001"},
            {
                "action": "expect_text",
                "area": "claim",
                "text": "Policyholder: Shan Mercer · Auto · Active",
                "says": "The lookup note names the policyholder",
            },
        ],
        "Note 'Policyholder: Shan Mercer · Auto · Active'",
    ),
    _case(
        "TC-107",
        "Lapsed policy POL-1002 cannot take a claim",
        "claim",
        "High",
        "claim;validation",
        [
            {"action": "open", "area": "claim", "says": "Open File a claim"},
            {"action": "fill", "target": "claim-policy", "value": "POL-1002", "says": "Policy number POL-1002"},
            {"action": "select", "target": "claim-incident-type", "value": "collision", "says": "What happened: collision"},
            {"action": "fill", "target": "claim-incident-date", "value": "2026-10-30", "says": "Date of incident 2026-10-30"},
            {"action": "fill", "target": "claim-location", "value": "Main St, Boston", "says": "Location Main St, Boston"},
            {"action": "click", "target": "claim-next", "says": "Go to the next step"},
            {
                "action": "expect_text",
                "area": "claim",
                "text": "Policy POL-1002 is lapsed; claims need an active policy.",
                "says": "The policy error explains the lapse",
            },
        ],
        "'Policy POL-1002 is lapsed; claims need an active policy.'",
    ),
    _case(
        "TC-213",
        "Search 'indu'",
        "policies",
        "Medium",
        "table;search",
        [
            {"action": "open", "area": "policies", "says": "Open the Policies table"},
            {"action": "expect_text", "area": "policies", "text": f"Showing 1{DASH}10 of 57 policies", "says": "57 policies"},
            {"action": "fill", "target": "policies-search", "value": "indu", "says": "Search for indu"},
            {"action": "expect_text", "area": "policies", "text": f"Showing 1{DASH}3 of 3 policies", "says": "3 policies"},
        ],
        f"'Showing 1{DASH}3 of 3 policies'",
    ),
    _case(
        "TC-290",
        "Late element",
        "dynamic",
        "Medium",
        "waits;smoke",
        [
            {"action": "open", "area": "dynamic", "says": "Open Waits & dynamic content"},
            {"action": "click", "target": "dyn-load-agent", "says": "Ask for the agent"},
            {
                "action": "expect_text",
                "area": "dynamic",
                "text": "Your agent: Morgan Ellis",
                "says": "The agent appears once loaded",
            },
        ],
        "'Your agent: Morgan Ellis' appears after the lookup",
    ),
]

CASES_BY_ID: dict[str, dict[str, Any]] = {c["id"]: c for c in TEST_CASES}


def element_keys() -> list[str]:
    """Every element key the seed cases use, page regions included (``page-<area>``), sorted."""
    keys: set[str] = set()
    for case in TEST_CASES:
        for step in case["steps"]:
            if "target" in step:
                keys.add(step["target"])
            if "area" in step:
                keys.add(f"page-{step['area']}")
    return sorted(keys)
