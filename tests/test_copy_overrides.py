"""``Scenario.copy()`` independence.

``copy()`` returns a deep copy of the scenario. The clone shares no
mutable state with the original — used by ``run_sweep`` to isolate
per-trial scenarios. Field overrides via ``copy(seed=..., ...)`` are
NOT supported; copy first, then mutate the clone (the setter / direct
attribute assignment path is the single canonical mutation surface).
"""

from __future__ import annotations

from format_helpers import read_valid

from jupedsim_scenarios import Scenario


def _scenario() -> Scenario:
    data = read_valid("waiting_corridor")
    data["simulation"].update({"seed": 42, "max_time": 60})
    return Scenario(raw=data)


def test_copy_returns_independent_scenario():
    s = _scenario()
    clone = s.copy()
    # Mutating the clone doesn't bleed into the original.
    clone.max_simulation_time = 999
    clone.seed = 7
    clone.model_type = "SocialForceModel"
    assert s.max_simulation_time == 60
    assert s.seed == 42
    assert s.model_type == "CollisionFreeSpeedModel"


def test_copy_then_assign_is_the_canonical_field_change_pattern():
    s = _scenario()
    clone = s.copy()
    clone.seed = 99
    clone.max_simulation_time = 120
    assert clone.seed == 99
    assert clone.max_simulation_time == 120
    assert s.seed == 42
    assert s.max_simulation_time == 60


def test_copy_clones_raw_deeply():
    # raw is a nested dict; the deep copy must give the clone its own
    # nested mutable state so the setters don't reach back.
    s = _scenario()
    s.raw["editor"] = {"ui": {"zoom": 1}}
    clone = s.copy()
    clone.raw["start_areas"]["hall"]["initial"]["number"] = 99
    clone.raw["editor"]["ui"]["zoom"] = 2
    assert s.raw["start_areas"]["hall"]["initial"]["number"] == 10
    assert s.raw["editor"]["ui"]["zoom"] == 1
