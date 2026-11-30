"""The PharmacyAssist touch client, as a screen object: launch, sign in, search, dispense, witness.

Locators are the v1 AutomationIds. Messages on screen come from the server and are checked as written.
"""

from __future__ import annotations

from pathlib import Path

from pywinauto import Application

from screens.base import DEFAULT_TIMEOUT, Screen, until

TILES = {"cabinet": "btnCabinet", "section": "btnSection", "drawer": "btnDrawer", "bin": "btnBin"}


class PharmacyAssist(Screen):
    def __init__(self, exe: Path, server_url: str, data: Path, release: str = "v1") -> None:
        self.exe, self.server_url, self.data, self.release = exe, server_url, data, release
        self.app: Application | None = None

    def start(self) -> PharmacyAssist:
        self.data.mkdir(parents=True, exist_ok=True)
        cmd = (f'"{self.exe}" --server {self.server_url} --data "{self.data}" --release {self.release} '
               "--poll-ms 100")
        self.app = Application(backend="uia").start(cmd, timeout=DEFAULT_TIMEOUT)
        super().__init__(self.app.window(auto_id="MainForm", control_type="Window"))
        self.wait_text("lblStation", lambda t: t == "Station: connected", "the station to connect")
        return self

    def stop(self) -> None:
        if self.app is not None:
            self.app.kill()

    # ── sign-in ─────────────────────────────────────────────────────────────
    def sign_in(self, user: str = "apatel", password: str = "harbor") -> PharmacyAssist:
        self.set_text("txtUser", user)
        self.set_text("txtPassword", password)
        self.press("btnSignIn")
        return self

    def signed_in_as(self) -> str:
        return self.text("lblUser")

    def wait_signed_in(self, name: str) -> str:
        return self.wait_text("lblUser", lambda t: name in t, f"to be signed in as {name}")

    def login_message(self, predicate=bool) -> str:  # noqa: ANN001 - a str -> bool check
        return self.wait_text("lblLoginMessage", predicate, "a sign-in message")

    def sign_out(self) -> None:
        self.press("btnSignOut")
        until(lambda: self.exists("btnSignIn"), "the sign-in panel")

    # ── search ──────────────────────────────────────────────────────────────
    def search(self, text: str) -> str:
        self.set_text("txtSearch", text)
        before = self.text("lblSearchMessage")
        self.press("btnSearch")
        return self.wait_text("lblSearchMessage", lambda t: bool(t) and t != before, "the search result")

    def search_message(self, predicate=bool) -> str:  # noqa: ANN001
        return self.wait_text("lblSearchMessage", predicate, "a search message")

    def results(self) -> list[str]:
        return [item.window_text() for item in self.find("lvResults").children(control_type="ListItem")]

    def pick(self, row: int = 0) -> None:
        self.find("lvResults").children(control_type="ListItem")[row].select()
        until(lambda: self.text("lblMedicine"), "the medicine to show")

    def medicine(self) -> str:
        return self.text("lblMedicine")

    def location(self) -> list[str]:
        """The tiles' texts: Cabinet A, Section 1, Drawer 1, Bin 01."""
        return [self.text(t) for t in TILES.values()]

    def selected_bin(self) -> str:
        return self.value("cboLocation")

    # ── dispensing ──────────────────────────────────────────────────────────
    def start_dispense(self, quantity: int = 1, nurse: bool = False, recipient: str | None = None) -> str:
        """Starts a dispense; for a controlled substance the witness dialog opens next (see ``witness``)."""
        if nurse:
            self.find("rbNurse").click_input()
            until(lambda: "N-" in self.value("cboRecipient"), "the nurses to be listed")
        if recipient:
            self.choose("cboRecipient", recipient)
        self.set_text("txtQuantity", str(quantity))
        before = self.text("lblDispenseMessage")
        self.click("btnStart")         # it may open the witness dialog, a modal: so with the mouse
        return self.dispense_message(lambda t: t != before)

    def enabled_tiles(self) -> list[str]:
        return [step for step, tile in TILES.items() if self.enabled(tile)]

    def open_step(self, step: str) -> None:
        tile = self.find(TILES[step])
        until(tile.is_enabled, f"the {step} tile to be enabled")
        tile.invoke()
        until(lambda: not self.enabled(TILES[step]) or self.text("lblDispenseMessage"), f"the {step} to open")

    def open_all(self) -> None:
        for step in TILES:
            self.open_step(step)
        until(lambda: self.enabled("btnConfirm"), "Confirm removal to be enabled")

    def confirm(self, count: int | None = None) -> str:
        if count is not None:
            self.set_text("txtCount", str(count))
        self.press("btnConfirm")
        return self.dispense_message(lambda t: t.startswith("Dispensed") or "refused" in t)

    def cancel(self) -> str:
        self.press("btnCancelDispense")
        return self.dispense_message(lambda t: "cancelled" in t)

    def dispense_message(self, predicate=bool) -> str:  # noqa: ANN001
        return self.wait_text("lblDispenseMessage", predicate, "a dispense message")

    def step_text(self) -> str:
        return self.text("lblStep")

    # ── the witness dialog ──────────────────────────────────────────────────
    def _witness_spec(self):  # noqa: ANN202 - a pywinauto WindowSpecification
        # UI Automation lists a modal dialog under the window that owns it, not as a top-level window.
        return self.root.child_window(auto_id="WitnessForm", control_type="Window")

    def witness_open(self, timeout: float = DEFAULT_TIMEOUT) -> bool:
        def present() -> bool:      # asks UI Automation afresh each time: a cached search misses a new modal
            kids = self.root.wrapper_object().children(control_type="Window")
            return any(w.element_info.automation_id == "WitnessForm" for w in kids)
        try:
            return bool(until(present, "the witness dialog", timeout=timeout)) if timeout else present()
        except TimeoutError:
            return False

    def witness(self) -> Screen:
        until(lambda: self.witness_open(0), "the witness dialog")
        return Screen(self._witness_spec())

    def witness_with_password(self, user: str, password: str = "harbor") -> None:
        w = self.witness()
        w.set_text("txtWitnessUser", user)
        w.set_text("txtWitnessPassword", password)
        w.press("btnWitnessVerify")
