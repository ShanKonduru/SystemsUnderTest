"""The simulated device: SE-01 -> SE-02 -> SE-03, one tick per second."""

from __future__ import annotations

from dataclasses import dataclass

from refox.alarm import AlarmManager
from refox.sigproc import Measurement, SignalProcessor
from refox.sim import Scenario, generate


@dataclass(frozen=True)
class Tick:
    measurement: Measurement
    spo2_true: float
    pr_true: float
    alarms: tuple[str, ...]


@dataclass
class Run:
    scenario: Scenario
    ticks: list[Tick]
    alarms: AlarmManager


def run_scenario(scenario: Scenario, alarms: AlarmManager | None = None) -> Run:
    proc = SignalProcessor(scenario.fs_hz)
    mgr = alarms if alarms is not None else AlarmManager()
    ticks: list[Tick] = []
    for s in generate(scenario):
        m = proc.push(s.t, s.red, s.ir)
        if m is None:
            continue
        mgr.update(m)
        spo2_true, pr_true, _ = scenario.truth_at(m.t)
        ticks.append(Tick(m, spo2_true, pr_true, tuple(sorted(mgr.active))))
    return Run(scenario, ticks, mgr)
