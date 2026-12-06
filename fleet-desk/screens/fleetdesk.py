"""The app (launch, record) and its windows: sign-in, the main window (fleet tree, vehicle grid, drivers, premium),
the vehicle dialog, the Save dialog and message boxes."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pywinauto.application import Application, WindowSpecification

from .base import DEFAULT_TIMEOUT, Screen, gone, until

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "bin" / "FleetDesk.exe"
MAIN_TITLE = "Harbor Mutual Fleet Desk 1.0"
SIGN_IN_TITLE = "Sign in - Harbor Mutual Fleet Desk"
RATING_TIMEOUT = 6.0    # the suite launches with --latency-ms 300; 12 s is a regression


@dataclass
class VehicleData:
    unit: str = "200-010"
    vin: str = "1FUJGLDR5CLBP8834"
    year: str = "2024"
    make: str = "Ford"
    model: str = "Transit"
    vclass: str = "Light"
    value: str = "42000"
    zip: str = "60601"


class VehicleDialog(Screen):
    def __init__(self, root: WindowSpecification) -> None:
        super().__init__(root)
        root.wait("visible", timeout=DEFAULT_TIMEOUT)

    def fill(self, v: VehicleData) -> VehicleDialog:
        self.set_text("txtUnit", v.unit)
        self.set_text("txtVin", v.vin)
        self.set_text("txtYear", v.year)
        self.choose("cboClass", v.vclass)
        self.set_value("cboMake", v.make)
        self.set_text("txtModel", v.model)
        self.set_text("txtValue", v.value)
        self.set_text("txtZip", v.zip)
        return self

    def save(self) -> None:
        self.press("btnSaveVehicle")

    def error(self) -> str:
        return until(lambda: self.text("txtVehicleError"), "an error")

    def closed(self) -> bool:
        return not self.root.exists(timeout=0)


class FleetDesk(Screen):
    """One launch of the app on fresh seed data, in its own folders."""

    def __init__(self, folder: Path, release: str = "v1") -> None:
        self.data = folder / "data"
        self.export = folder / "export"
        self.export.mkdir(parents=True, exist_ok=True)
        self.release = release
        self.process: subprocess.Popen[bytes] | None = None
        self.app: Application | None = None

    def start(self) -> None:
        assert EXE.exists(), f"{EXE} is missing: run build.bat"
        self.process = subprocess.Popen([str(EXE), "--reset", "--data", str(self.data), "--export-dir",
                                         str(self.export), "--latency-ms", "300", "--release", self.release])
        self.app = Application(backend="uia").connect(process=self.process.pid, timeout=30)
        super().__init__(self.app.window(title=MAIN_TITLE))

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=10)

    # --- the record -------------------------------------------------------------------------------------------

    def record(self) -> dict[str, Any]:
        return json.loads((self.data / "fleetdesk.json").read_text(encoding="utf-8"))

    def fleet_record(self, fleet: str) -> dict[str, Any]:
        return next(f for f in self.record()["fleets"] if f["id"] == fleet)

    def vehicle_record(self, fleet: str, unit: str) -> dict[str, Any] | None:
        return next((v for v in self.fleet_record(fleet)["vehicles"] if v["unit"] == unit), None)

    def activity_kinds(self) -> list[str]:
        return [a["kind"] for a in self.record()["activity"]]

    # --- sign-in ----------------------------------------------------------------------------------------------

    def sign_in(self, user: str = "agent", password: str = "harbor") -> Screen:
        assert self.app
        window = self.app.window(title=SIGN_IN_TITLE)
        window.wait("visible", timeout=30)
        dialog = Screen(window)
        dialog.set_text("txtUser", user)
        dialog.set_text("pwdPassword", password)      # a PasswordBox takes a value through UI Automation
        dialog.press("btnSignIn")
        return dialog

    def signed_in(self, user: str = "agent") -> FleetDesk:
        self.sign_in(user)
        self.root.wait("visible", timeout=DEFAULT_TIMEOUT)
        until(lambda: self.text("sbText") == f"Signed in as {user}.", "the main window")
        return self

    # --- fleets and vehicles ----------------------------------------------------------------------------------

    def select_fleet(self, fleet: str) -> None:
        tree = self.find("tvFleets")
        node = until(lambda: next(t for t in tree.children() if t.window_text().startswith(fleet + " ")), fleet)
        node.select()
        until(lambda: self.text("sbFleet").startswith(fleet + " "), f"fleet {fleet} shown")

    def tree_items(self) -> dict[str, list[str]]:
        """Each fleet node and its class nodes. Expanding a node creates its children a moment later: wait for them."""
        out = {}
        for node in self.find("tvFleets").children():
            node.expand()
            name = node.window_text()
            children = until(lambda n=node: [c.window_text() for c in n.children()
                                             if c.element_info.control_type == "TreeItem"], f"{name} expanded")
            out[name] = children
        return out

    def rows(self) -> list[list[str]]:
        """The grid rows WPF has created (only those on screen: the grid virtualizes)."""
        grid = self.find("dgVehicles")
        rows = [r for r in grid.children() if r.element_info.control_type == "DataItem"]
        return [[c.window_text() for c in r.children()] for r in rows]

    def find_row(self, unit: str) -> Any:
        grid = self.find("dgVehicles")
        return until(lambda: next(r for r in grid.children() if r.element_info.control_type == "DataItem"
                                  and r.children() and r.children()[0].window_text() == unit), f"row {unit}")

    def search(self, text: str) -> None:
        self.set_text("txtSearch", text)

    def count(self) -> str:
        return self.text("txtCount")

    def open_add(self) -> VehicleDialog:
        self.click("btnAdd")
        return VehicleDialog(self.root.child_window(title_re="Add vehicle - .*", control_type="Window"))

    def open_edit(self, unit: str) -> VehicleDialog:
        self.search(unit)
        self.find_row(unit).select()
        self.click("btnEdit")
        return VehicleDialog(self.root.child_window(title_re=f"Edit vehicle {unit} - .*", control_type="Window"))

    def tab(self, auto_id: str) -> None:
        self.find(auto_id).select()

    def message_box(self, title: str) -> Screen:
        box = until(lambda: next(w for w in self.root.wrapper_object().descendants(control_type="Window")
                                 if w.window_text() == title), f"message box '{title}'")
        assert self.app
        screen = Screen(self.app.window(handle=box.handle))
        screen.handle = box.handle
        return screen

    def answer(self, title: str, button: str) -> None:
        box = self.message_box(title)
        box.root.child_window(title=button, control_type="Button").wrapper_object().click_input()
        until(lambda: gone(box.handle), f"'{title}' to close")

    def save_as(self, path: Path) -> None:
        """Answers the native Save dialog: types the full path in File name, then presses Enter."""
        dialog = self.root.child_window(title="Export the vehicle schedule", control_type="Window")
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
