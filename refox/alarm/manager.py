"""Alarm manager: low-SpO2 physiological alarm and the two-step silence.

Requirements implemented here: SYS-07 (high-priority alarm when SpO2 <= limit for >= 5 s),
SW-ALM-02 (condition delay + signal generation delay <= 10 s), USE-02 (two-step silence, 2 min).
The alarm is non-latching: it ends when SpO2 rises above the limit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from refox.sigproc import Measurement

# --- configuration (DO-ALM, revision 1.0.0) --------------------------------------------------------
LOW_SPO2_DEFAULT_LIMIT = 90.0      # %
CONDITION_DELAY_S = 5.0            # SYS-07: SpO2 <= limit for >= 5 s
SIGNAL_GENERATION_DELAY_S = 0.5    # annunciator latency budget (display + buzzer driver)
SILENCE_CONFIRM_WINDOW_S = 5.0     # USE-02: confirm within this time after the first press
SILENCE_DURATION_S = 120.0         # HS-04: auto-reactivation after 2 min
MEASUREMENT_PERIOD_S = 1.0         # SE-02 emits one measurement per second


class Priority(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass
class Alarm:
    code: str
    priority: Priority
    condition_start: float      # time the alarm condition began (first qualifying measurement)
    raised_at: float            # time the alarm manager raised it
    signal_at: float            # time the audible/visual signal starts
    ended_at: float | None = None


@dataclass
class AlarmManager:
    low_spo2_limit: float = LOW_SPO2_DEFAULT_LIMIT
    active: dict[str, Alarm] = field(default_factory=dict)
    history: list[Alarm] = field(default_factory=list)
    _low_held_s: float = 0.0
    _low_start: float | None = None
    _silence_pressed_at: float | None = None
    _silenced_until: float | None = None

    # -- measurements --------------------------------------------------------------------------
    def update(self, m: Measurement) -> None:
        self._update_low_spo2(m)

    def _update_low_spo2(self, m: Measurement) -> None:
        low = m.spo2 is not None and m.spo2 <= self.low_spo2_limit
        if not low:
            self._low_held_s = 0.0
            self._low_start = None
            self._end("LOW_SPO2", m.t)
            return
        if self._low_start is None:
            self._low_start = m.t - MEASUREMENT_PERIOD_S
        self._low_held_s += MEASUREMENT_PERIOD_S
        if self._low_held_s > CONDITION_DELAY_S and "LOW_SPO2" not in self.active:
            self._raise("LOW_SPO2", Priority.HIGH, self._low_start, m.t)

    def _raise(self, code: str, priority: Priority, start: float, t: float) -> None:
        alarm = Alarm(code, priority, start, t, t + SIGNAL_GENERATION_DELAY_S)
        self.active[code] = alarm
        self.history.append(alarm)

    def _end(self, code: str, t: float) -> None:
        alarm = self.active.pop(code, None)
        if alarm is not None:
            alarm.ended_at = t

    # -- audible signal and silence (USE-02) ---------------------------------------------------
    def press_silence(self, t: float) -> None:
        """First step: arms the silence; nothing is silenced yet."""
        self._silence_pressed_at = t

    def confirm_silence(self, t: float) -> bool:
        """Second step: silences for 2 min if it follows a press within the confirm window."""
        pressed = self._silence_pressed_at
        self._silence_pressed_at = None
        if pressed is None or t - pressed > SILENCE_CONFIRM_WINDOW_S:
            return False
        self._silenced_until = t + SILENCE_DURATION_S
        return True

    def audible(self, t: float) -> bool:
        """True when an active alarm is sounding at time t."""
        if self._silenced_until is not None and t < self._silenced_until:
            return False
        return any(a.signal_at <= t for a in self.active.values())
