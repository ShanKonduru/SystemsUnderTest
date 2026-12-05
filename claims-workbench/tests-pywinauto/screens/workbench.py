"""The app (launch, windows, record) and its main window: sign-in, inbox, native menu and the native Save dialog."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from pywinauto import Desktop
from pywinauto.application import Application

from .base import DEFAULT_TIMEOUT, Screen, until
from .claim import ClaimWindow

ROOT = Path(__file__).resolve().parents[2]
ELECTRON = ROOT / "node_modules" / "electron" / "dist" / "electron.exe"
MAIN_TITLE = "Harbor Mutual Claims Workbench 1.0"


class Workbench(Screen):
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
        assert ELECTRON.exists(), f"{ELECTRON} is missing: run npm ci in {ROOT}"
        self.process = subprocess.Popen([
            str(ELECTRON), str(ROOT), "--reset", "--data", str(self.data), "--export-dir", str(self.export),
            "--attach-dir", str(self.export), "--latency-ms", "300", "--release", self.release,
        ])
        self.app = Application(backend="uia").connect(process=self.process.pid, timeout=30)
        super().__init__(self.app.window(title=MAIN_TITLE))
        self.root.wait("visible", timeout=30)

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"], capture_output=True)

    def windows(self, title_prefix: str) -> list[Any]:
        assert self.process
        return [w for w in Desktop(backend="uia").windows(process=self.process.pid)
                if w.window_text().startswith(title_prefix)]

    # --- the record -------------------------------------------------------------------------------------------

    def record(self) -> dict[str, Any]:
        return json.loads((self.data / "workbench.json").read_text(encoding="utf-8"))

    def claim_record(self, claim_id: str) -> dict[str, Any]:
        return next(c for c in self.record()["claims"] if c["id"] == claim_id)

    def activity_kinds(self) -> list[str]:
        return [a["kind"] for a in self.record()["activity"]]

    # --- sign-in ----------------------------------------------------------------------------------------------

    def sign_in(self, user: str = "jlee", password: str = "harbor") -> None:
        self.set_text("signin-user", user)
        self.set_text("signin-password", password)
        self.press("btn-sign-in")

    def signed_in(self, user: str = "jlee") -> Workbench:
        self.sign_in(user)
        self.find("inbox-table")
        # Signing in ends by focusing the search box; a menu opened before that would be closed by it.
        until(lambda: self.text("status-text").startswith("Signed in as"), "sign-in to finish")
        return self

    # --- inbox ------------------------------------------------------------------------------------------------

    def row_cells(self, claim_id: str) -> list[str]:
        """The cells of a claim's inbox row (rows have no ids: find the cell with the claim number)."""
        cell = self.root.child_window(title=claim_id, control_type="DataItem")
        row = until(cell.wrapper_object, f"inbox row {claim_id}").parent()
        return [c.window_text() for c in row.children()]

    def row_count(self) -> int:
        table = self.find("inbox-table")
        rows = [r for r in table.children() if r.element_info.control_type == "DataItem" and r.children()]
        return len(rows) - 1                       # the header row

    def select_row(self, claim_id: str) -> None:
        """Focuses a claim's row, which selects it (keyboard-style; no mouse)."""
        cell = until(self.root.child_window(title=claim_id, control_type="DataItem").wrapper_object, f"row {claim_id}")
        cell.parent().set_focus()

    def open_claim(self, claim_id: str) -> ClaimWindow:
        self.select_row(claim_id)
        self.press("btn-open-claim")
        assert self.app
        window = ClaimWindow(self.app.window(title=f"{claim_id} - Claim details"), claim_id)
        window.root.wait("visible", timeout=DEFAULT_TIMEOUT)
        until(lambda: claim_id in window.text("claim-heading"), f"claim {claim_id} loaded")
        return window

    # --- native menu and dialog -------------------------------------------------------------------------------

    def menu(self, keys: str, item: str) -> None:
        """Opens a menu with its access key (Alt+F...), then invokes an item by the start of its Name.

        The keys only reach the menu bar while the window has the keyboard; a new window can lose it for a moment,
        so a menu that doesn't open is tried again.
        """
        def entry() -> Any:
            return next((m for m in self.root.descendants(control_type="MenuItem")
                         if m.window_text().startswith(item)), None)

        for _ in range(3):
            self.root.set_focus()
            self.root.type_keys(keys)
            try:
                found = until(entry, f"menu item {item}", timeout=3)
                break
            except TimeoutError:
                self.root.type_keys("{ESC}{ESC}")
        else:
            raise TimeoutError(f"the menu with {keys} did not open")
        found.invoke()

    def save_as(self, title: str, path: Path) -> None:
        """Answers the native Save dialog: types the full path in File name and presses Enter."""
        dialog = self.root.child_window(title=title, control_type="Window")
        dialog.wait("visible", timeout=DEFAULT_TIMEOUT)
        name = until(lambda: next(e for e in dialog.descendants(control_type="Edit")
                                  if e.element_info.name.startswith("File name")), "the File name box")
        name.set_edit_text(str(path))
        name.type_keys("{ENTER}")
        until(lambda: not dialog.exists(timeout=0), "the Save dialog to close")
