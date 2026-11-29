"""``Scenario.scale_agents``: count mode refuses at the capacity boundary,
flow mode keeps the spawn rate, and each mode refuses the wrong kind of
start area."""

from __future__ import annotations

import copy
import pathlib

import pytest

from jupedsim_scenarios import (
    PRACTICAL_PACKING_FACTOR,
    CapacityError,
    max_agents_for_distribution,
    scale_agents,
)

DIST = "jps-distributions_0"


def _area(scenario):
    return scenario.start_areas[DIST]


def _profile(scenario):
    return scenario.raw["agent_profiles"][_area(scenario)["profiles"][0]["profile"]]


def test_max_agents_matches_app_rule(corridor_scenario):
    # 4 x 5 m start area, radius 0.15: floor(20 / (pi * 0.0225) * 0.5) = 141
    assert PRACTICAL_PACKING_FACTOR == 0.5
    assert max_agents_for_distribution(corridor_scenario, DIST) == 141


def test_max_agents_uses_the_largest_profile_radius(corridor_scenario):
    big = copy.deepcopy(_profile(corridor_scenario))
    big["radius"]["mean"] = 0.3
    corridor_scenario.raw["agent_profiles"]["big"] = big
    _area(corridor_scenario)["profiles"].append({"profile": "big", "share": 1})
    # 20 m2 at radius 0.3: floor(20 / (pi * 0.09) * 0.5) = 35
    assert max_agents_for_distribution(corridor_scenario, DIST) == 35


def test_max_agents_without_profiles_uses_the_agent_default(corridor_scenario):
    _area(corridor_scenario).pop("profiles")
    corridor_scenario.raw.pop("agent_profiles")
    corridor_scenario.raw["model"]["agent_defaults"] = {"radius": 0.3, "desired_speed": 1.2}
    assert max_agents_for_distribution(corridor_scenario, DIST) == 35


def test_max_agents_subtracts_obstacles(corridor_scenario):
    region = corridor_scenario.raw["geometry"]["regions"][0]
    region["holes"] = [[[1, 1], [3, 1], [3, 3], [1, 3]]]
    # 20 m2 minus a 4 m2 hole
    assert max_agents_for_distribution(corridor_scenario, DIST) == 113


def test_max_agents_names_an_unknown_start_area(corridor_scenario):
    with pytest.raises(KeyError, match="nope"):
        max_agents_for_distribution(corridor_scenario, "nope")


def test_count_mode_passes_at_capacity(corridor_scenario):
    limit = max_agents_for_distribution(corridor_scenario, DIST)
    corridor_scenario.set_initial_count(DIST, 1)
    corridor_scenario.scale_agents(limit)
    assert _area(corridor_scenario)["initial"]["number"] == limit


def test_count_mode_refuses_one_over_capacity_and_leaves_scenario_untouched(corridor_scenario):
    limit = max_agents_for_distribution(corridor_scenario, DIST)
    corridor_scenario.set_initial_count(DIST, 1)
    before = copy.deepcopy(corridor_scenario.raw)
    with pytest.raises(CapacityError, match="mode='flow'") as exc:
        corridor_scenario.scale_agents(limit + 1)
    assert DIST in str(exc.value)
    assert f"requested {limit + 1}, max {limit}" in str(exc.value)
    assert corridor_scenario.raw == before
    assert isinstance(exc.value, ValueError)


def test_count_mode_rounds_and_scales_arrivals(corridor_scenario):
    corridor_scenario.set_initial_count(DIST, 3)
    corridor_scenario.set_arrivals(DIST, [{"start": 0, "end": 10, "number": 10}])
    corridor_scenario.scale_agents(2.5)
    assert _area(corridor_scenario)["arrivals"][0]["number"] == 25
    assert _area(corridor_scenario)["initial"]["number"] == 8


def test_count_mode_leaves_a_density_untouched(corridor_scenario):
    _area(corridor_scenario)["initial"] = {"density": 0.5}
    corridor_scenario.scale_agents(2)
    assert _area(corridor_scenario)["initial"] == {"density": 0.5}


def test_scale_agents_function_alias(corridor_scenario):
    scale_agents(corridor_scenario, 2)
    assert _area(corridor_scenario)["initial"]["number"] == 20


def test_factor_must_be_positive(corridor_scenario):
    with pytest.raises(ValueError, match="factor"):
        corridor_scenario.scale_agents(0)


def test_flow_mode_refuses_a_start_area_without_arrivals(corridor_scenario):
    with pytest.raises(ValueError, match="arrivals"):
        corridor_scenario.scale_agents(2, mode="flow")


def test_flow_mode_keeps_rate_and_the_initial_population(corridor_scenario):
    corridor_scenario.set_arrivals(DIST, [{"start": 2, "end": 12, "number": 20}])
    corridor_scenario.scale_agents(3, mode="flow")
    (window,) = _area(corridor_scenario)["arrivals"]
    assert (window["start"], window["end"], window["number"]) == (2, 32, 60)
    assert window["number"] / (window["end"] - window["start"]) == pytest.approx(2.0)
    assert _area(corridor_scenario)["initial"] == {"number": 10}


def test_flow_mode_stretches_every_window(corridor_scenario):
    corridor_scenario.set_arrivals(
        DIST,
        [
            {"start": 0, "end": 10, "number": 10},
            {"start": 10, "end": 20, "number": 20},
        ],
    )
    corridor_scenario.scale_agents(2, mode="flow")
    windows = _area(corridor_scenario)["arrivals"]
    assert [w["number"] for w in windows] == [20, 40]
    assert [(w["start"], w["end"]) for w in windows] == [(0, 20), (20, 40)]


# --- placement dry run -----------------------------------------------------
# Exported app scenario: four static start areas of 10 agents, radius 0.2.
# The capacity formula allows 23 in 'jps-distributions_2' but the placer
# fits only 17 with seed 2, so the formula alone is optimistic.

FOUR_START_AREAS = pathlib.Path(__file__).parent / "fixtures" / "four_start_areas"


@pytest.fixture
def four_start_areas():
    pytest.importorskip("jupedsim")
    from jupedsim_scenarios import load_scenario

    return load_scenario(str(FOUR_START_AREAS))


def test_dry_run_refuses_count_the_placer_cannot_fit(four_start_areas):
    four_start_areas.seed = 2
    assert max_agents_for_distribution(four_start_areas, "jps-distributions_2") == 23
    before = copy.deepcopy(four_start_areas.raw)
    with pytest.raises(CapacityError, match="mode='flow'") as exc:
        four_start_areas.scale_agents(2)
    assert "'jps-distributions_2': requested 20, fits 17 with this seed" in str(exc.value)
    assert four_start_areas.raw == before


def test_dry_run_passes_when_the_placer_fits(four_start_areas):
    four_start_areas.seed = 2
    four_start_areas.scale_agents(1.5)
    counts = [a["initial"]["number"] for a in four_start_areas.start_areas.values()]
    assert counts == [15, 15, 15, 15]


def test_dry_run_is_seed_specific(four_start_areas):
    # The scenario's own seed (420) places 20 everywhere; the sweep applies
    # the check once for that seed, so seed 2 can still fail per trial.
    four_start_areas.scale_agents(2)
    counts = [a["initial"]["number"] for a in four_start_areas.start_areas.values()]
    assert counts == [20, 20, 20, 20]
