"""What every screen object shares: finding elements, waiting for states, and acting on elements the way that works.

Locators are the v1 AutomationIds, which in WPF are the elements' x:Names ("txtVin"), the way a recorded script would
have them. The suite therefore passes on release v1 and breaks on v2-v4.

Rules of WPF automation the helpers encode (see the README's "traps"):
- wait for a state, never sleep a fixed time (``until``);
- open dialogs and message boxes with the mouse or a shortcut: a modal window holds UI Automation calls until it closes;
- grid rows, tree items and list items have no AutomationIds: find them by their text (and a row's Name is the class of
  the object behind it unless the app names it);
- the grid only creates the rows on screen (virtualization): search or scroll to reach the rest.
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
        """A TextBlock's text (its Name)."""
        return self.find(auto_id).window_text()

    def value(self, auto_id: str) -> str:
        """A text box's value."""
        return self.find(auto_id).legacy_properties().get("Value", "")

    def name(self, auto_id: str) -> str:
        """The UI Automation Name: for a field, the Label that targets it."""
        return self.find(auto_id).element_info.name

    def enabled(self, auto_id: str) -> bool:
        return self.find(auto_id).is_enabled()

    def set_text(self, auto_id: str, text: str) -> None:
        self.find(auto_id).set_edit_text(text)

    def press(self, auto_id: str) -> None:
        """Clicks a button through UI Automation Invoke."""
        until(lambda: self.find(auto_id).is_enabled(), f"'{auto_id}' enabled")
        self.find(auto_id).invoke()

    def click(self, auto_id: str) -> None:
        """Clicks a button with the mouse: for buttons that open a dialog or a message box."""
        until(lambda: self.find(auto_id).is_enabled(), f"'{auto_id}' enabled")
        self.find(auto_id).click_input()

    def check(self, auto_id: str, on: bool = True) -> None:
        box = self.find(auto_id)
        if bool(box.get_toggle_state()) != on:
            box.click_input()
        until(lambda: bool(self.find(auto_id).get_toggle_state()) == on, f"'{auto_id}' checked={on}")

    def choose(self, auto_id: str, item: str) -> None:
        """Picks a drop-down item through UI Automation: WPF raises SelectionChanged for it."""
        self.find(auto_id).select(item)
        until(lambda: self.find(auto_id).selected_text() == item, f"'{item}' chosen in '{auto_id}'")

    def set_value(self, auto_id: str, text: str) -> None:
        """Sets an editable combo box's text (ValuePattern)."""
        self.find(auto_id).iface_value.SetValue(text)
