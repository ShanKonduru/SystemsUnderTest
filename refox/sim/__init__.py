"""SE-01 sensor front-end (simulated): deterministic, seeded PPG scenarios."""

from refox.sim.scenario import Scenario, Segment, load_scenario, load_scenario_set
from refox.sim.generator import Sample, generate

__all__ = ["Scenario", "Segment", "Sample", "generate", "load_scenario", "load_scenario_set"]
