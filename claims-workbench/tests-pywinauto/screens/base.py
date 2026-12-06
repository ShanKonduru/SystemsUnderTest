"""What every screen object shares: finding elements, waiting for states, and acting on them the way that works.

Locators are the v1 AutomationIds (Chromium reports an element's HTML id as its AutomationId), the way a recorded
script would have them. The suite therefore passes on release v1 and breaks on v2-v4.

Rules of automating an Electron app through UI Automation that the helpers encode (see the README's "traps"):
- only elements with a semantic role carry their id: a plain <span> or <div> is folded into its parent;
- a status element (role=status, <output>) is a StatusBar whose Name is its label; its text is in child Text elements;
- choose drop-down items by typing their text: the options are not in the tree while the list is closed;
- wait for a state, never sleep a fixed time (``until``).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from pywinauto.application import WindowSpecification
from pywinauto.base_wrapper import BaseWrapper

DEFAULT_TIMEOUT = 10.0
SCREEN_TIMEOUT = 8.0  # the suite launches with --latency-ms 300; a fraud screen near 12 s is a regression

T = TypeVar("T")


def until(probe: Callable[[], T], what: str, timeout: float = DEFAULT_TIMEOUT, interval: float = 0.1) -> T:
    """Polls ``probe`` until it returns something truthy.

    Errors while the UI settles count as "not yet"; an AssertionError from the probe ends the wait at once.
    """
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while True:
        try:
            result = probe()
            if result:
                return result
        except AssertionError:
            raise
        except Exception as exc:  # noqa: BLE001 - an element that is not there yet raises; keep waiting
            last = exc
        if time.monotonic() > deadline:
            detail = f" (last error: {last})" if last else ""
            raise TimeoutError(f"timed out after {timeout:g} s waiting for {what}{detail}")
        time.sleep(interval)


def eventually(probe: Callable[[], T], expected: T, what: str, timeout: float = DEFAULT_TIMEOUT) -> T:
    """Waits until ``probe()`` equals ``expected``; on a timeout, asserts on the last value so the failure shows it."""
    try:
        until(lambda: probe() == expected, what, timeout)
    except TimeoutError:
        assert probe() == expected, what
    return expected


class Screen:
    """A window, located by a pywinauto window specification."""

    def __init__(self, root: WindowSpecification) -> None:
        self.root = root

    def find(self, auto_id: str, timeout: float = DEFAULT_TIMEOUT) -> BaseWrapper:
        spec = self.root.child_window(auto_id=auto_id)
        return until(spec.wrapper_object, f"element '{auto_id}'", timeout)

    def exists(self, auto_id: str) -> bool:
        return self.root.child_window(auto_id=auto_id).exists(timeout=0)

    def text(self, auto_id: str) -> str:
        """What an element shows: its child Text elements (status elements), else its Name."""
        el = self.find(auto_id)
        parts = [c.window_text() for c in el.descendants() if c.element_info.control_type == "Text"]
        return " ".join(p for p in parts if p) or el.window_text()

    def items(self, auto_id: str) -> list[str]:
        """The Names of a list's items (ListItem elements)."""
        return [c.window_text() for c in self.find(auto_id).children() if c.element_info.control_type == "ListItem"]

    def value(self, auto_id: str) -> str:
        return self.find(auto_id).iface_value.CurrentValue

    def name(self, auto_id: str) -> str:
        """The UI Automation Name: for a field, its label."""
        return self.find(auto_id).element_info.name

    def enabled(self, auto_id: str) -> bool:
        return self.find(auto_id).is_enabled()

    def set_text(self, auto_id: str, text: str) -> None:
        """Sets a field's value (UI Automation ValuePattern); Chromium fires the page's input event."""
        self.find(auto_id).set_edit_text(text)

    def choose(self, auto_id: str, item: str) -> None:
        """Picks a drop-down item by typing its text: Chromium selects it and fires the change event."""
        box = self.find(auto_id)
        box.set_focus()
        box.type_keys(item.replace(" ", "{SPACE}"), pause=0.02)
        until(lambda: box.legacy_properties().get("Value") == item, f"'{item}' chosen in '{auto_id}'")

    def press(self, auto_id: str) -> None:
        """Clicks a button through the Invoke pattern (no mouse: buttons in the page never open a native modal)."""
        until(lambda: self.find(auto_id).is_enabled(), f"'{auto_id}' enabled")
        self.find(auto_id).invoke()

    def tab(self, auto_id: str) -> None:
        self.find(auto_id).select()

    def check(self, auto_id: str, on: bool = True) -> None:
        box = self.find(auto_id)
        if bool(box.get_toggle_state()) != on:
            box.toggle()


def answer_file_dialog(dialog: WindowSpecification, path: str) -> None:
    """Answers a native Save or Open dialog: types the full path in File name, checks it is there, presses Enter.

    Typed, not set through the ValuePattern: the common file dialog can ignore a value set that way and keep its
    default name.
    """
    dialog.wait("visible", timeout=DEFAULT_TIMEOUT)
    name = until(lambda: next(e for e in dialog.descendants(control_type="Edit")
                              if e.element_info.name.startswith("File name")), "the File name box")
    name.set_focus()
    name.type_keys("^a{BACKSPACE}", pause=0.02)
    typed = "".join("{" + c + "}" if c in "+^%~(){}" else c for c in path)     # pywinauto's special keys, escaped
    name.type_keys(typed, with_spaces=True, pause=0.01)
    until(lambda: name.legacy_properties().get("Value") == path, "the path typed in File name")
    name.type_keys("{ENTER}")
    until(lambda: not dialog.exists(timeout=0), "the file dialog to close")
