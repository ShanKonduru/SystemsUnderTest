"""How a generated script must look, per language: what ``get_conventions`` returns to the model.

The scripted model (``render.py``) follows exactly these conventions; an LLM gets them from the tool.
"""

from __future__ import annotations

from typing import Any

from scriptgen_agent.render import LABEL_CSS, ROLE_CSS

COMMON = [
    "One self-contained file per test case and UI release; no shared base classes or page objects.",
    "Read LAB_URL (default http://127.0.0.1:8400) and LAB_RELEASE (default: the release the script is for) from the "
    "environment, and open the lab at <LAB_URL>/?release=<LAB_RELEASE>#/<area> for an 'open' step.",
    "Locate every element by role and accessible name (or by label when its role is null), exactly as get_locators "
    "reports them for the script's release, scoped to the page region (role region, the region's name) that holds it. "
    "Pages that are not shown stay in the DOM, hidden.",
    "Never locate by id, name attribute, class, CSS id selector or data-testid: they change between releases.",
    "Write one comment per test-case step ('Step <n>: <what it says>') and implement the step below it.",
    "Assert every expected result: expect_text = the region shows the text; expect_text_matches = a line of the "
    "region matches the regular expression; expect_hash = the URL ends with the hash; expect_visible = the element "
    "is shown.",
    "Never sleep for a fixed time; wait for the expected state (auto-waiting, WebDriverWait).",
]

LANGUAGE_RULES: dict[str, dict[str, Any]] = {
    "python": {
        "framework": "Playwright for Python (sync API) with pytest",
        "file_name": "test_tc_<digits>_<release>.py, e.g. test_tc_089_v1.py",
        "structure": [
            "A pytest fixture 'page' that launches Chromium (BROWSER_CHANNEL env var for msedge/chrome, HEADLESS=0 "
            "to show it) with a 1366x900 viewport, yields a page and closes the browser.",
            "One test function test_tc_<digits>(page).",
            "Region: page.get_by_role('region', name=<region name>, exact=True); elements: "
            "<region>.get_by_role(<role>, name=<name>, exact=True) or <region>.get_by_label(<name>, exact=True).",
            "Assertions with playwright's expect(): to_be_visible(), get_by_text(<text>, exact=True), "
            "get_by_text(re.compile(<pattern>)), expect(page).to_have_url(re.compile(<escaped hash>$)).",
        ],
        "run": "python -m pytest <file>   (pip install pytest playwright; playwright install chromium)",
    },
    "java": {
        "framework": "Selenium WebDriver 4 for Java with JUnit 5",
        "file_name": "Tc<digits><RELEASE>Test.java in package harbor.generated, e.g. Tc089V1Test.java",
        "structure": [
            "Class Tc<digits><RELEASE>Test with @BeforeEach starting ChromeDriver, or EdgeDriver when BROWSER=edge "
            "(headless unless HEADLESS=0, window 1366x900), a WebDriverWait of 10 s, and @AfterEach quitting it.",
            "One @Test method tc<digits>().",
            "Selenium has no role locators: find candidates with the CSS for the role (role_css below), keep the "
            "displayed one whose getAccessibleName() equals the name, inside the region element (role region).",
            "Date and time inputs: set the value with JavaScript and dispatch input and change events.",
            "Assertions with org.junit.jupiter.api.Assertions, after waiting with the WebDriverWait.",
        ],
        "role_css": ROLE_CSS,
        "label_css": LABEL_CSS,
        "run": "runners/java: mvn test (Selenium 4.54, JUnit 5)",
    },
    "vbnet": {
        "framework": "Selenium WebDriver 4 for .NET, in VB.NET, with NUnit",
        "file_name": "Tc<digits><RELEASE>Test.vb in namespace Harbor.Generated, e.g. Tc089V1Test.vb",
        "structure": [
            "Public Class Tc<digits><RELEASE>Test marked <TestFixture>, with <SetUp> starting ChromeDriver, or "
            "EdgeDriver when BROWSER=edge (headless unless HEADLESS=0, window 1366x900), a WebDriverWait of 10 s, "
            "and <TearDown> quitting it.",
            "One <Test> Public Sub Tc<digits>().",
            "Selenium has no role locators: find candidates with the CSS for the role (role_css below), keep the "
            "displayed one whose ComputedAccessibleLabel equals the name, inside the region element (role region).",
            "Date and time inputs: set the value with JavaScript and dispatch input and change events.",
            "Select is a VB keyword: name the option helper SelectOption. Assertions with NUnit's Assert.That(..., "
            "Iz.True, message), after waiting with the WebDriverWait.",
        ],
        "role_css": ROLE_CSS,
        "label_css": LABEL_CSS,
        "run": "runners/vbnet: dotnet test (Selenium 4.54, NUnit 3)",
    },
}


def conventions(language: str) -> dict[str, Any]:
    return {"language": language, "rules": COMMON, **LANGUAGE_RULES[language]}
