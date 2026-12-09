"""Data-staleness banner (SW-APP-05: 'data stale' when no measurement for > 15 s; HS-06).

The app keeps one timer. Every measurement re-arms it; when it expires the banner is shown. While the
BLE link is down the 'disconnected' banner takes precedence and the timer is cancelled; after the link
comes back the timer runs again.
"""

from __future__ import annotations

from enum import StrEnum

STALE_AFTER_S = 15.0


class Banner(StrEnum):
    NONE = "none"
    STALE = "data stale"
    DISCONNECTED = "disconnected"


class StalenessMonitor:
    def __init__(self) -> None:
        self.connected = False
        self._deadline: float | None = None
        self.last_value_t: float | None = None

    def on_connect(self, t: float) -> None:
        self.connected = True
        if self.last_value_t is None:
            self._deadline = t + STALE_AFTER_S

    def on_disconnect(self, t: float) -> None:
        self.connected = False
        self._deadline = None

    def on_measurement(self, t: float) -> None:
        self.last_value_t = t
        self._deadline = t + STALE_AFTER_S

    def banner(self, t: float) -> Banner:
        if not self.connected:
            return Banner.DISCONNECTED
        if self._deadline is not None and t > self._deadline:
            return Banner.STALE
        return Banner.NONE
