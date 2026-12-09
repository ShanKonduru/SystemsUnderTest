from __future__ import annotations

from refox.sigproc import Measurement, Status


def m(t: float, spo2: float | None, sqi: float = 0.99, probe_off: bool = False) -> Measurement:
    """A measurement as SE-02 would emit it, for driving SE-03 directly."""
    status = Status.OK if spo2 is not None else Status.SIGNAL_INADEQUATE
    return Measurement(t, spo2, None if spo2 is None else 75.0, sqi, 2.0, status, probe_off)


def first_time(scenario, predicate, step: float = 0.01) -> float:
    """First time at which predicate(true SpO2) holds in the scenario."""
    t = 0.0
    while t < scenario.duration_s:
        if predicate(scenario.truth_at(t)[0]):
            return t
        t += step
    raise AssertionError("condition never reached")
