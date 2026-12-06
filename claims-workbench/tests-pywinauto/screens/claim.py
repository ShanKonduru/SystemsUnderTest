"""A claim window: estimate, fraud screen, decision, notes, documents and the in-page dialogs."""

from __future__ import annotations

from pathlib import Path

from pywinauto.application import WindowSpecification

from .base import SCREEN_TIMEOUT, Screen, answer_file_dialog, until


class ClaimWindow(Screen):
    def __init__(self, root: WindowSpecification, claim_id: str) -> None:
        super().__init__(root)
        self.claim_id = claim_id

    def add_line(self, category: str, description: str, qty: object, unit: object) -> None:
        self.choose("line-category", category)
        self.set_text("line-description", description)
        self.set_text("line-qty", str(qty))
        self.set_text("line-unit", str(unit))
        self.press("btn-add-line")

    def line_count(self) -> int:
        table = self.find("estimate-table")
        return sum(1 for r in table.children() if r.element_info.control_type == "DataItem" and r.children()) - 1

    def save_estimate(self, lines: list[tuple[str, str, object, object]]) -> None:
        self.tab("tab-estimate")
        for i, line in enumerate(lines):
            self.add_line(*line)
            until(lambda n=i + 1: self.line_count() == n, f"line {i + 1} added")
        self.press("btn-save-estimate")
        until(lambda: self.text("estimate-message") == "Estimate saved.", "the estimate saved")

    def run_screen(self, expected: str) -> None:
        self.tab("tab-decision")
        self.press("btn-run-screen")
        try:
            until(lambda: self.text("screen-result") == expected, f"fraud screen {expected}", SCREEN_TIMEOUT)
        except TimeoutError:
            assert self.text("screen-result") == expected, "the fraud screen did not finish in time"

    def deny(self, reason: str, note: str = "") -> None:
        self.tab("tab-decision")
        self.press("btn-deny")
        self.choose("deny-reason", reason)
        if note:
            self.set_text("deny-note", note)
        self.press("btn-confirm-deny")

    def status(self) -> str:
        return self.text("claim-status")

    def attach(self, path: Path) -> None:
        """Attach document… opens the native Open dialog: type the full path in File name and press Enter."""
        self.tab("tab-notes")
        self.press("btn-attach")
        answer_file_dialog(self.root.child_window(title="Attach a document", control_type="Window"), str(path))
