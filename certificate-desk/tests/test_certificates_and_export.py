import csv

import pytest

from screens import CertificateDesk, until
from screens.base import gone
from screens.certdesk import EXPORT
from screens.dialogs import CERTS_INFO, VOID


@pytest.mark.catches("phantom_void")
def test_voiding_a_certificate(signed_in: CertificateDesk) -> None:
    desk = signed_in
    dialog = desk.open_certificates("HMB-3001")
    assert dialog.rows()[0][0::4] == ["COI-3001-001", "Issued"]
    dialog.select("COI-3001-001")
    dialog.click(VOID)
    box = desk.message_box("Void certificate")
    box.root.child_window(title="Yes", control_type="Button").wrapper_object().click_input()
    until(lambda: dialog.text(CERTS_INFO) == "Certificate COI-3001-001 voided.", "the confirmation")
    assert dialog.rows()[0][4] == "Voided"
    saved = desk.certificate("COI-3001-001")
    assert (saved["status"], saved["voided_by"]) == ("Voided", "agent")
    dialog.close()
    until(lambda: desk.row("HMB-3001")[5] == "0", "the list's count")


def test_answering_no_keeps_the_certificate(signed_in: CertificateDesk) -> None:
    desk = signed_in
    dialog = desk.open_certificates("HMB-3001")
    dialog.select("COI-3001-001")
    dialog.click(VOID)
    box = desk.message_box("Void certificate")
    box.root.child_window(title="No", control_type="Button").wrapper_object().click_input()
    until(lambda: gone(box.handle), "the message box to close")
    assert dialog.rows()[0][4] == "Issued"
    assert desk.certificate("COI-3001-001")["status"] == "Issued"


@pytest.mark.catches("csv_unquoted")
def test_export_writes_every_certificate_as_valid_csv(signed_in: CertificateDesk) -> None:
    desk = signed_in
    file = desk.export / "certificates.csv"
    desk.click(EXPORT)
    desk.save_as(file)
    until(lambda: desk.status(0).startswith("Exported"), "the export")
    assert desk.status(0) == f"Exported 2 certificates to {file}."
    with file.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 3
    assert all(len(r) == 9 for r in rows), [r for r in rows if len(r) != 9]
    assert rows[1][:4] == ["COI-3001-001", "HMB-3001", "Okafor & Sons, LLC", "City of Springfield"]
    assert desk.activity_kinds()[-1] == "certificates_exported"


def test_the_menu_exports_too(signed_in: CertificateDesk) -> None:
    desk = signed_in
    file = desk.export / "from-menu.csv"
    desk.menu("File", "Export log")
    desk.save_as(file)
    until(lambda: desk.status(0).startswith("Exported"), "the export")
    assert file.exists()


def test_about_is_a_native_message_box(signed_in: CertificateDesk) -> None:
    desk = signed_in
    desk.root.set_focus()
    desk.root.type_keys("{F1}")
    box = desk.message_box("About Certificate Desk")
    texts = [t.window_text() for t in box.root.wrapper_object().descendants(control_type="Text")]
    assert any("UI release v1" in t for t in texts), texts
    box.root.child_window(title="OK", control_type="Button").wrapper_object().click_input()
    until(lambda: gone(box.handle), "the message box to close")
