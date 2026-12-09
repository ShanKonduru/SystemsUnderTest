"""python -m refox run <scenario.json>   prints the device's output, one line per second."""

from __future__ import annotations

import sys

from refox.device import run_scenario
from refox.sim import load_scenario


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "run":
        print(__doc__.strip())
        return 2
    run = run_scenario(load_scenario(argv[1]))
    print("RefOx (FICTITIOUS, not a medical device)")
    print(f"{'t':>5} {'true':>6} {'spo2':>6} {'pr':>6} {'sqi':>5}  status             alarms")
    for k in run.ticks:
        m = k.measurement
        spo2 = "--" if m.spo2 is None else f"{m.spo2:.1f}"
        pr = "--" if m.pr is None else f"{m.pr:.0f}"
        print(f"{m.t:5.0f} {k.spo2_true:6.1f} {spo2:>6} {pr:>6} {m.sqi:5.2f}  {m.status.value:<18} "
              f"{','.join(k.alarms)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
