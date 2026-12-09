"""SW-SIG-03 (TC-SIG-03): SpO2 accuracy on the reference scenario set."""

import json
import math

from refox.device import run_scenario
from refox.sim import load_scenario_set

ARMS_LIMIT = 3.0


def test_arms_over_scenario_set(scenario_dir):
    version, scenarios = load_scenario_set(scenario_dir / "reference")
    settle = json.loads((scenario_dir / "reference" / "set.json").read_text())["settle_s"]
    errors = []
    for sc in scenarios:
        for tick in run_scenario(sc).ticks:
            m = tick.measurement
            if m.t < settle or not 70 <= tick.spo2_true <= 100:
                continue
            assert m.spo2 is not None, f"{sc.id}: no SpO2 at t={m.t} on a clean signal"
            errors.append(m.spo2 - tick.spo2_true)
    arms = math.sqrt(sum(e * e for e in errors) / len(errors))
    bias = sum(errors) / len(errors)
    print(f"RefOx (fictitious) {version}: {len(scenarios)} scenarios, {len(errors)} readings, "
          f"Arms {arms:.2f} % over 70-100 % SpO2 (limit {ARMS_LIMIT} %), bias {bias:+.2f} %")
    assert arms <= ARMS_LIMIT


def test_perfusion_index_range(scenario_dir):
    _, scenarios = load_scenario_set(scenario_dir / "reference")
    for sc in scenarios:
        expected = sc.segments[-1].perfusion_index
        readings = [t.measurement.pi for t in run_scenario(sc).ticks if t.measurement.t >= 10]
        assert readings and all(r is not None for r in readings)
        mean = sum(readings) / len(readings)
        assert abs(mean - expected) <= 0.2 * expected, f"{sc.id}: PI {mean:.2f} vs {expected}"
