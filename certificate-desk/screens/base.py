"""What every screen object shares: finding controls, waiting for states, and acting on controls the way that works.

Locators are the v1 AutomationIds, which for a Win32 control is its control ID ("1202"), the way a recorded script
would have them. The suite therefore passes on release v1 and breaks on v2-v4.

Rules of Win32 automation the helpers encode (see the README's "traps"):
- wait for a state, never sleep a fixed time (``until``);
- click with the mouse anything that opens a modal dialog or a message box: UI Automation's Invoke (BM_CLICK) waits
  until the dialog closes;
- choose drop-down list items with the keyboard: a selection set through UI Automation sends no CBN_SELCHANGE;
- a static text's Name is its text; an empty one borrows the Name of the static before it.
"""

from __future__ import annotations

import ctypes
import time
from collections.abc import Callable
from typing import TypeVar

from pywinauto.application import WindowSpecification
from pywinauto.base_wrapper import BaseWrapper

DEFAULT_TIMEOUT = 10.0

T = TypeVar("T")


def until(probe: Callable[[], T], what: str, timeout: float = DEFAULT_TIMEOUT, interval: float = 0.1) -> T:
    """Polls ``probe`` until it returns something truthy; an AssertionError from the probe ends the wait at once."""
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while True:
        try:
            result = probe()
            if result:
                return result
        except AssertionError:
            raise
        except Exception as exc:  # noqa: BLE001 - a control that is not there yet raises; keep waiting
            last = exc
        if time.monotonic() > deadline:
            detail = f" (last error: {last})" if last else ""
            raise TimeoutError(f"timed out after {timeout:g} s waiting for {what}{detail}")
        time.sleep(interval)


def gone(handle: int) -> bool:
    """A window has closed. (A closed window's UI Automation element raises instead of answering, so ask Win32.)"""
    return not ctypes.windll.user32.IsWindow(handle)


class Screen:
    """A window, located by a pywinauto window specification."""

    def __init__(self, root: WindowSpecification) -> None:
        self.root = root
        self.handle = 0             # set for message boxes, to tell when they close (gone)

    def find(self, auto_id: str, timeout: float = DEFAULT_TIMEOUT) -> BaseWrapper:
        return until(self.root.child_window(auto_id=auto_id).wrapper_object, f"control '{auto_id}'", timeout)

    def text(self, auto_id: str) -> str:
        """A static text's text (its Name)."""
        return self.find(auto_id).window_text()

    def value(self, auto_id: str) -> str:
        """An edit, combo box or date picker's value."""
        return self.find(auto_id).legacy_properties().get("Value", "")

    def name(self, auto_id: str) -> str:
        """The UI Automation Name: for a field, the label before it."""
        return self.find(auto_id).element_info.name

    def enabled(self, auto_id: str) -> bool:
        return self.find(auto_id).is_enabled()

    def set_text(self, auto_id: str, text: str) -> None:
        self.find(auto_id).set_edit_text(text)

    def press(self, auto_id: str) -> None:
        """Clicks a button that doesn't open a modal window (UI Automation Invoke)."""
        until(lambda: self.find(auto_id).is_enabled(), f"'{auto_id}' enabled")
        self.find(auto_id).invoke()

    def click(self, auto_id: str) -> None:
        """Clicks a button with the mouse: for buttons that open a dialog or a message box."""
        until(lambda: self.find(auto_id).is_enabled(), f"'{auto_id}' enabled")
        self.find(auto_id).click_input()

    def check(self, auto_id: str, on: bool = True) -> None:
        """Checks a check box (Toggle pattern) or selects a radio button (SelectionItem pattern) with the mouse."""
        box = self.find(auto_id)
        if box.element_info.control_type == "RadioButton":
            if on and not box.is_selected():
                box.click_input()
            until(lambda: bool(self.find(auto_id).is_selected()) == on, f"'{auto_id}' selected={on}")
            return
        if bool(box.get_toggle_state()) != on:
            box.click_input()
        until(lambda: bool(self.find(auto_id).get_toggle_state()) == on, f"'{auto_id}' checked={on}")

    def choose(self, auto_id: str, item: str) -> None:
        """Picks a drop-down list item with the keyboard, so the app sees a real selection change."""
        box = self.find(auto_id)
        box.set_focus()
        box.type_keys("{HOME}")
        for _ in range(30):
            if self.value(auto_id) == item:
                return
            box.type_keys("{DOWN}")
        raise AssertionError(f"'{item}' is not in '{auto_id}'")

    def set_date(self, auto_id: str, iso: str) -> None:
        """Types a date into a date picker shown as yyyy-MM-dd: year, then month, then day."""
        year, month, day = iso.split("-")
        picker = self.find(auto_id)
        picker.set_focus()
        picker.type_keys("{LEFT}{LEFT}{LEFT}" + year + "{RIGHT}" + month + "{RIGHT}" + day, pause=0.03)
        until(lambda: self.value(auto_id) == iso, f"{auto_id} = {iso}")
