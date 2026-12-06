"""The Issue certificate and Certificates dialogs. Both are owned by the main window, so UI Automation lists them
under it, not as top-level windows."""

from __future__ import annotations

from dataclasses import dataclass

from pywinauto.application import WindowSpecification

from .base import DEFAULT_TIMEOUT, Screen, until

# v1 control IDs (= AutomationIds)
POLICY_INFO, HOLDER, ADDRESS, CITY, STATE, ZIP = "1201", "1202", "1203", "1204", "1205", "1206"
ADDITIONAL_INSURED, WAIVER, OPERATIONS, EFFECTIVE = "1207", "1208", "1209", "1210"
EMAIL_DELIVERY, MAIL_DELIVERY, EMAIL, PREVIEW, FEE, ISSUE_ERROR, ISSUE_OK, ISSUE_CANCEL = (
    "1212", "1213", "1214", "1215", "1216", "1217", "1218", "1219")
CERTS_INFO, CERTIFICATES, VOID, CERTS_CLOSE = "1301", "1302", "1303", "1304"


@dataclass
class Holder:
    holder: str = "City of Springfield"
    address: str = "100 Main Street"
    city: str = "Springfield"
    state: str = "IL"
    zip: str = "62701"
    email: str = "permits@springfield.example"


class IssueDialog(Screen):
    def __init__(self, root: WindowSpecification) -> None:
        super().__init__(root)
        root.wait("visible", timeout=DEFAULT_TIMEOUT)

    def fill(self, h: Holder) -> IssueDialog:
        self.set_text(HOLDER, h.holder)
        self.set_text(ADDRESS, h.address)
        self.set_text(CITY, h.city)
        self.choose(STATE, h.state)
        self.set_text(ZIP, h.zip)
        if h.email:
            self.set_text(EMAIL, h.email)
        return self

    def fee(self) -> str:
        self.press(PREVIEW)
        return until(lambda: self.text(FEE).removeprefix("Fee: "), "the fee")

    def issue(self) -> None:
        """Presses Issue; the dialog closes when the certificate is issued."""
        self.press(ISSUE_OK)

    def error(self) -> str:
        """The error under the form. (Empty, a static borrows the Name of the static before it: wait for text.)"""
        return until(lambda: (t := self.text(ISSUE_ERROR)) and not t.startswith("Fee:") and t, "an error")

    def closed(self) -> bool:
        return not self.root.exists(timeout=0)


class CertificatesDialog(Screen):
    def __init__(self, root: WindowSpecification) -> None:
        super().__init__(root)
        root.wait("visible", timeout=DEFAULT_TIMEOUT)

    def rows(self) -> list[list[str]]:
        items = [i for i in self.find(CERTIFICATES).children() if i.element_info.control_type == "ListItem"]
        return [[c.window_text() for c in i.children()] for i in items]

    def select(self, number: str) -> None:
        item = until(lambda: next(i for i in self.find(CERTIFICATES).children() if i.window_text() == number), number)
        item.select()

    def close(self) -> None:
        self.press(CERTS_CLOSE)
