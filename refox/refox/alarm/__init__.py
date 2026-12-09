"""SE-03 alarm manager (IEC 62304 class C in the fictitious design)."""

from refox.alarm.manager import (
    LOW_SPO2_DEFAULT_LIMIT,
    LOW_SPO2_LIMIT_RANGE,
    Alarm,
    AlarmManager,
    Priority,
)

__all__ = ["Alarm", "AlarmManager", "LOW_SPO2_DEFAULT_LIMIT", "LOW_SPO2_LIMIT_RANGE", "Priority"]
