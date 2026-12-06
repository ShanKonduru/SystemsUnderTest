"""The app (launch, record) and its windows: sign-in, the main window with the policy list, the native menu, the
Save dialog and message boxes."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from pywinauto.application import Application

from .base import DEFAULT_TIMEOUT, Screen, until
from .dialogs import CertificatesDialog, IssueDialog

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "app" / "bin" / "CertificateDesk.exe"
MAIN_TITLE = "Harbor Mutual Certificate Desk 1.0"
SIGN_IN_TITLE = "Sign in - Harbor Mutual Certificate Desk"

# v1 control IDs (= AutomationIds)
USER, PASSWORD, SIGN_IN_ERROR, SIGN_IN = "1101", "1102", "1103", "1104"
SEARCH, FIND, LINE, ACTIVE_ONLY, POLICIES = "1001", "1002", "1003", "1004", "1010"
ISSUE, VIEW, EXPORT, STATUS = "1020", "1021", "1022", "1030"


class CertificateDesk(Screen):
    """One launch of the app on fresh seed data, in its own folders."""

    def __init__(self, folder: Path, release: str = "v1") -> None:
        self.data = folder / "data"
        self.export = folder / "export"
        self.export.mkdir(parents=True, exist_ok=True)
        self.release = release
        self.process: subprocess.Popen[bytes] | None = None
        self.app: Application | None = None

    # --- lifecycle --------------------------------------------------------------------------------------------

    def start(self) -> None:
        assert EXE.exists(), f"{EXE} is missing: run app\\build.bat"
        self.process = subprocess.Popen([str(EXE), "--reset", "--data", str(self.data), "--export-dir",
                                         str(self.export), "--release", self.release])
        self.app = Application(backend="uia").connect(process=self.process.pid, timeout=20)
        super().__init__(self.app.window(title=MAIN_TITLE))

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=10)

    # --- the record -------------------------------------------------------------------------------------------

    def record(self) -> dict[str, Any]:
        return json.loads((self.data / "certdesk.json").read_text(encoding="utf-8"))

    def certificate(self, number: str) -> dict[str, Any]:
        return next(c for c in self.record()["certificates"] if c["number"] == number)

    def activity_kinds(self) -> list[str]:
        return [a["kind"] for a in self.record()["activity"]]

    # --- sign-in ----------------------------------------------------------------------------------------------

    @property
    def sign_in_window(self) -> Screen:
        assert self.app
        window = self.app.window(title=SIGN_IN_TITLE)
        window.wait("visible", timeout=DEFAULT_TIMEOUT)
        return Screen(window)

    def sign_in(self, user: str = "agent", password: str = "harbor") -> Screen:
        dialog = self.sign_in_window
        dialog.set_text(USER, user)
        dialog.set_text(PASSWORD, password)
        dialog.press(SIGN_IN)
        return dialog

    def signed_in(self, user: str = "agent") -> CertificateDesk:
        self.sign_in(user)
        self.root.wait("visible", timeout=DEFAULT_TIMEOUT)
        until(lambda: self.status(0) == f"Signed in as {user}.", "the main window")
        return self

    # --- main window ------------------------------------------------------------------------------------------

    def status(self, part: int = 0) -> str:
        """A status bar part: 0 message, 1 policy count, 2 user, 3 release."""
        parts = [c.window_text() for c in self.find(STATUS).children()]
        return parts[part] if part < len(parts) else ""

    def rows(self) -> list[list[str]]:
        """The policy list: one list of cell texts per row."""
        items = [i for i in self.find(POLICIES).children() if i.element_info.control_type == "ListItem"]
        return [[c.window_text() for c in i.children()] for i in items]

    def row(self, policy: str) -> list[str]:
        return next(r for r in self.rows() if r[0] == policy)

    def select(self, policy: str) -> None:
        item = until(lambda: next(i for i in self.find(POLICIES).children() if i.window_text() == policy),
                     f"policy {policy} in the list")
        item.select()
        until(lambda: item.is_selected(), f"{policy} selected")

    def open_issue(self, policy: str) -> IssueDialog:
        self.select(policy)
        self.click(ISSUE)
        return IssueDialog(self.root.child_window(title=f"Issue certificate - {policy}", control_type="Window"))

    def open_certificates(self, policy: str) -> CertificatesDialog:
        self.select(policy)
        self.click(VIEW)
        return CertificatesDialog(self.root.child_window(title=f"Certificates - {policy}", control_type="Window"))

    def menu(self, top: str, item: str) -> None:
        """Opens a menu of the menu bar with the mouse and picks an item by the start of its Name.

        The open popup is a "Menu" element named after its menu, under the main window (not under the menu item).
        """
        self.root.child_window(title=top, control_type="MenuItem").wrapper_object().click_input()
        popup = self.root.child_window(control_type="Menu", title=top)
        entry = until(lambda: next(m for m in popup.wrapper_object().descendants(control_type="MenuItem")
                                   if m.window_text().startswith(item)), f"menu item {item}")
        entry.click_input()

    def save_as(self, path: Path) -> None:
        """Answers the native Save dialog: types the full path in File name, then presses Enter."""
        dialog = self.root.child_window(title="Export the certificate log", control_type="Window")
        dialog.wait("visible", timeout=DEFAULT_TIMEOUT)
        name = until(lambda: next(e for e in dialog.descendants(control_type="Edit")
                                  if e.element_info.name.startswith("File name")), "the File name box")
        name.set_focus()
        name.type_keys("^a{BACKSPACE}", pause=0.02)
        typed = "".join("{" + c + "}" if c in "+^%~(){}" else c for c in str(path))
        name.type_keys(typed, with_spaces=True, pause=0.01)
        until(lambda: name.legacy_properties().get("Value") == str(path), "the path typed in File name")
        name.type_keys("{ENTER}")
        until(lambda: not dialog.exists(timeout=0), "the Save dialog to close")

    def message_box(self, title: str) -> Screen:
        """A native message box owned by the main window or one of its dialogs."""
        box = until(lambda: next(w for w in self.root.wrapper_object().descendants(control_type="Window")
                                 if w.window_text() == title), f"message box '{title}'")
        assert self.app
        screen = Screen(self.app.window(handle=box.handle))
        screen.handle = box.handle
        return screen
