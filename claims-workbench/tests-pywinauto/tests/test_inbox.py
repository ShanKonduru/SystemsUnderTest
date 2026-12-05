import csv

import pytest

from screens import Workbench, until


def test_the_inbox_filters_by_text_status_and_assignment(wb: Workbench) -> None:
    wb.signed_in("jlee")
    wb.set_text("filter-text", "okafor")
    until(lambda: wb.text("status-count") == "1 claim", "the text filter")
    assert wb.row_cells("CLM-2002")[1] == "Okafor & Sons, LLC"
    wb.set_text("filter-text", "")
    wb.choose("filter-status", "Open")
    until(lambda: wb.text("status-count") == "4 claims", "the status filter")
    wb.check("filter-mine")
    until(lambda: wb.text("status-count") == "3 claims", "the assigned-to-me filter")
    assert wb.row_count() == 3


@pytest.mark.catches("export_unquoted")
def test_export_writes_every_visible_claim_as_valid_csv(wb: Workbench) -> None:
    wb.signed_in("jlee")
    file = wb.export / "inbox.csv"
    wb.find("btn-export").click_input()            # opens a native dialog: click, don't wait on Invoke
    wb.save_as("Export the inbox", file)
    until(lambda: wb.text("status-text").startswith("Exported"), "the export")
    assert wb.text("status-text") == f"Exported 8 claims to {file}."
    with file.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 9
    assert all(len(r) == 9 for r in rows), [r for r in rows if len(r) != 9]
    assert next(r for r in rows if r[0] == "CLM-2002")[2] == "Okafor & Sons, LLC"
    assert wb.activity_kinds()[-1] == "inbox_exported"


def test_the_native_menu_exports_too(wb: Workbench) -> None:
    wb.signed_in("jlee")
    file = wb.export / "from-menu.csv"
    wb.menu("%f", "Export inbox")
    wb.save_as("Export the inbox", file)
    until(lambda: wb.text("status-text").startswith("Exported"), "the export")
    assert file.exists()
