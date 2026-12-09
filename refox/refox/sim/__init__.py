"""SE-01 sensor front-end (simulated): deterministic, seeded PPG scenarios."""

from refox.sim.generator import Sample, generate
from refox.sim.scenario import Scenario, Segment, load_scenario, load_scenario_set

__all__ = ["Sample", "Scenario", "Segment", "generate", "load_scenario", "load_scenario_set"]
