"""The generator and the static checks: every seed script passes, and each kind of broken script is caught."""

from __future__ import annotations

import pytest

from scriptgen_agent import checks, locators, render
from scriptgen_agent.conventions import conventions
from scriptgen_agent.seed import CASES_BY_ID, LANGUAGES, RELEASES, TEST_CASES


def run_check(language: str, content: str, case_id: str = "TC-089", release: str = "v1") -> list[str]:
    case = CASES_BY_ID[case_id]
    result = checks.check(
        language,
        content,
        class_name=render.file_stem(case_id, release, language),
        case=case,
        locators=locators.for_case(case, release),
    )
    assert result["passed"] == (not result["findings"])
    return [f["code"] for f in result["findings"]]


def script(language: str, case_id: str = "TC-089", release: str = "v1", **kw) -> str:
    case = CASES_BY_ID[case_id]
    return render.render(language, case, locators.for_case(case, release), **kw)


@pytest.mark.parametrize("language", list(LANGUAGES))
@pytest.mark.parametrize("release", RELEASES)
def test_every_seed_script_passes_the_checks(language, release):
    for case in TEST_CASES:
        assert run_check(language, script(language, case["id"], release), case["id"], release) == []


def test_file_names_follow_the_conventions():
    assert render.file_name("TC-089", "v1", "python") == "test_tc_089_v1.py"
    assert render.file_name("TC-089", "v4", "java") == "Tc089V4Test.java"
    assert render.file_name("TC-213", "v2", "vbnet") == "Tc213V2Test.vb"
    for lang in LANGUAGES:
        c = conventions(lang)
        assert c["language"] == lang and c["rules"] and c["structure"] and c["run"]
    assert "button" in conventions("java")["role_css"]


def test_scripts_use_the_release_names_and_one_comment_per_step():
    v1, v4 = script("python"), script("python", release="v4")
    assert '"Get my quote"' in v1 and '"See my price"' in v4 and "Get my quote" not in v4
    assert "Step 12: The premium is $620.00 / year" in v1
    java = script("java", "TC-003")
    assert 'click(byRole(driver, "link", "Harbor Mutual Automation Lab home"));' in java
    assert 'expectHash("#/overview");' in java and 'region("Harbor Mutual Automation Lab")' in java
    vb = script("vbnet", "TC-107", "v4")
    assert 'Click(ByRole(claim, "button", "Next step"))' in vb and 'SelectOption(ByRole(claim, "combobox"' in vb
    assert 'Fill(ByLabel(claim, "Incident date"), "2026-10-30")' in vb


def test_without_assertions_the_expectations_become_comments_and_the_checks_miss_it():
    for lang, mark in (("python", "expect("), ("java", "expectText("), ("vbnet", "ExpectText(")):
        body = script(lang, assertions=False)
        assert "Expect: $620.00 / year" in body
        test_part = body.split("def test_")[-1] if lang == "python" else body.split("@Test")[-1] if lang == "java" else body.split("<Test>")[-1]
        assert mark + "quote" not in test_part.split("helpers")[0]
        assert run_check(lang, body) == []  # a known blind spot of the static checks


def test_python_findings():
    good = script("python")
    assert run_check("python", good.replace("def test_tc_089(page", "def test_tc_089(page:"))[0] == "SYNTAX"
    assert run_check("python", good.replace("def test_tc_089", "def check_tc_089")) == ["NO_TEST"]
    assert run_check("python", good.replace("from playwright.sync_api import", "from selenium import")) == [
        "WRONG_FRAMEWORK"
    ]
    assert run_check("python", good.replace('"Mercer"', '"Mercer")\n    time.sleep(1') ) == ["FIXED_SLEEP"]
    assert run_check("python", good.replace("page.wait_for_load_state", "x") + "\npage.wait_for_timeout(500)\n") == [
        "FIXED_SLEEP"
    ]
    brittle = good.replace('quote.get_by_role("textbox", name="First name", exact=True)', 'page.locator("#quote-first-name")')
    assert run_check("python", brittle) == ["MISSING_LOCATOR", "BRITTLE_LOCATOR"]
    testid = good + '\nX = "[data-testid=quote-zip]"\n'
    assert run_check("python", testid) == ["BRITTLE_LOCATOR"]
    no_premium = good.replace('"$620.00 / year"', '"$1 / year"').replace("$620.00 / year", "")
    assert run_check("python", no_premium) == ["MISSING_EXPECTATION"]
    v1_names_for_v4 = run_check("python", good.replace("_v1", "_v4"), release="v4")
    assert set(v1_names_for_v4) == {"MISSING_LOCATOR"} and len(v1_names_for_v4) == 8


def test_java_findings():
    good = script("java")
    assert run_check("java", good.replace("class Tc089V1Test", "class Other")) == ["CLASS_NAME"]
    assert run_check("java", good.replace("@Test", "@Disabled")) == ["NO_TEST"]
    assert run_check("java", good.rstrip().removesuffix("}"))[0] == "SYNTAX"
    assert run_check("java", good + "\n)")[0] == "SYNTAX"
    assert run_check("java", good.replace('"auto"', '"auto'))[0] == "SYNTAX"
    assert run_check("java", good + "\n/* never closed")[0] == "SYNTAX"
    assert run_check("java", good + '\nString t = """\nnever closed')[0] == "SYNTAX"
    assert run_check("java", good.replace("import org.openqa.selenium.", "import com.example.")) == ["WRONG_FRAMEWORK"]
    assert run_check("java", good.replace("@Test", "@Test /* \"} */ // \"x")) == []
    extras = good + '\nclass More { String a = """\n  block "Get my quote"\n"""; char q = \'"\'; char e = \'\\\'\'; String u = "\\u0041\\n"; }\n'
    assert run_check("java", extras) == []
    assert run_check("java", good.replace('"Mercer"', '"Mercer"); Thread.sleep(500') ) == ["FIXED_SLEEP"]
    assert run_check("java", good.replace('byRole(quote, "button", "Get my quote")', 'driver.findElement(By.id("quote-submit"))')) == [
        "MISSING_LOCATOR",
        "BRITTLE_LOCATOR",
    ]


def test_vbnet_findings():
    good = script("vbnet")
    assert run_check("vbnet", good.replace("Public Class Tc089V1Test", "Public Class Other").replace(
        "End Class", "End Class")) == ["CLASS_NAME"]
    assert run_check("vbnet", good.replace("<Test>", "<Ignore>")) == ["NO_TEST"]
    assert run_check("vbnet", good.replace("        End Sub\n\n        ' ----", "\n        ' ----", 1))[0] == "SYNTAX"
    assert run_check("vbnet", good.replace("End Namespace", "End Class"))[0] == "SYNTAX"
    assert run_check("vbnet", good.replace('"auto")', '"auto)'))[0] == "SYNTAX"
    assert run_check("vbnet", good.replace("Imports OpenQA.", "Imports Some.")) == ["WRONG_FRAMEWORK"]
    assert run_check("vbnet", good.replace('"Mercer")', '"Mercer")\n            Threading.Thread.Sleep(500)')) == [
        "FIXED_SLEEP"
    ]
    extra = '''
Module Extra
    REM a remark with "quotes
    Sub More()
        Dim c As Char = "x"c
        Dim n As Integer = 0
        Do
            n += 1
        Loop
        While n < 3
            n += 1
        End While
        Select Case n
            Case 3
                n = 0
        End Select
        Try
            n = 1
        Catch
        End Try
        Using s As New IO.StringReader("a ""quoted"" text")
        End Using
        Dim f = Function(x As Integer) As Integer
                    Return x
                End Function
    End Sub
End Module
'''
    assert run_check("vbnet", good + extra) == []
    for broken in ("Module M\nSub A()\nNext\nEnd Sub\nEnd Module\n", "Module M\nSub A()\nLoop\nEnd Sub\nEnd Module\n"):
        assert run_check("vbnet", good + broken)[0] == "SYNTAX"


def test_unknown_elements_are_reported():
    with pytest.raises(KeyError, match="no element 'nope'"):
        locators.element("nope", "v1")
