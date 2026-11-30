"""Population shares, profile values and setters on an area that mixes profiles."""

from __future__ import annotations

import pytest
from format_helpers import bare_document

from jupedsim_scenarios import (
    PopulationMixError,
    Scenario,
    ScenarioFormatError,
    ScenarioRunner,
    load_population_presets,
)
from jupedsim_scenarios.population import allocate_counts

KEY = "jps-distributions_0"


def test_allocate_counts_sums_to_n():
    assert allocate_counts([70, 30], 200) == [140, 60]
    assert allocate_counts([34, 33, 33], 10) == [4, 3, 3]
    assert allocate_counts([50, 50], 1) == [1, 0]
    assert allocate_counts([34, 33, 33], 2) == [1, 1, 0]


def _profile_document(field, spec):
    """A start area of three agents whose one profile sets ``field`` to ``spec``.

    With ``spec`` None the profile leaves ``field`` out and there is no agent
    default for it.
    """
    data = bare_document(10, 5)
    other = {"radius": 0.2, "desired_speed": 1.2}
    other.pop(field)
    ((name, value),) = other.items()
    profile = {name: {"distribution": "constant", "mean": value}}
    if spec is not None:
        profile[field] = spec
    data["agent_profiles"] = {"a": profile}
    exit_area = {"region": "floor", "boundary": [[9, 2], [10, 2], [10, 3], [9, 3]]}
    data["exits"] = {"e": {"areas": [exit_area]}}
    data["start_areas"] = {
        "hall": {
            "region": "floor",
            "boundary": [[1, 1], [4, 1], [4, 4], [1, 4]],
            "initial": {"number": 3},
            "profiles": [{"profile": "a", "share": 1}],
        }
    }
    return data


def _set_up(data) -> None:
    with ScenarioRunner(Scenario(raw=data), seed=1) as runner:
        result = runner.result()
    result.cleanup()


_RADIUS_ZERO = "a radius mean of 0 fails at set-up with a bare OverflowError"
_SPEED_ZERO = "a desired-speed mean of 0 sets up and runs"


@pytest.mark.parametrize(
    "field,spec",
    [
        ("radius", None),
        ("desired_speed", {"mean": 1.3, "distribution": "uniform"}),
        ("desired_speed", {"mean": float("nan"), "distribution": "constant"}),
        ("radius", {"mean": -0.2, "distribution": "constant"}),
        ("desired_speed", {"mean": 1.3, "std": -0.1, "distribution": "gaussian"}),
        pytest.param(
            "radius",
            {"mean": 0.0, "distribution": "constant"},
            marks=pytest.mark.xfail(strict=True, reason=_RADIUS_ZERO),
        ),
        pytest.param(
            "desired_speed",
            {"mean": 0.0, "distribution": "constant"},
            marks=pytest.mark.xfail(strict=True, reason=_SPEED_ZERO),
        ),
    ],
)
def test_profile_values_rejected(field, spec):
    """A profile has radius and desired speed, each constant or gaussian with
    a finite mean above 0 and a std of at least 0; else the set-up fails."""
    with pytest.raises(ScenarioFormatError, match=r"agent_profiles\.a|start_areas\.hall"):
        _set_up(_profile_document(field, spec))


def test_presets_load():
    assert "general_population" in load_population_presets()["profiles"]


# -- direct setters on a mix area -------------------------------------------

MIX_PROFILE = {
    "desired_speed": {"mean": 1.2, "distribution": "constant"},
    "radius": {"mean": 0.3, "distribution": "constant"},
}
OWNED_MSG = "radius and desired speed come from its 2 profiles"


def _mix_scenario(corridor_scenario):
    corridor_scenario.raw["agent_profiles"] = {"a": MIX_PROFILE, "b": MIX_PROFILE}
    area = corridor_scenario.start_areas[KEY]
    area["profiles"] = [{"profile": "a", "share": 1}, {"profile": "b", "share": 1}]
    return corridor_scenario


@pytest.mark.parametrize(
    "kwargs",
    [
        {"radius": 0.25},
        {"radius_std": 0.01},
        {"radius_distribution": "gaussian"},
        {"desired_speed": 1.0},
        {"desired_speed_std": 0.1},
        {"desired_speed_distribution": "gaussian"},
        {"v0": 1.0},
    ],
)
def test_set_agent_params_rejects_owned_keys_on_mix_area(corridor_scenario, kwargs):
    scenario = _mix_scenario(corridor_scenario)
    with pytest.raises(PopulationMixError, match=OWNED_MSG):
        scenario.set_agent_params(0, **kwargs)


def test_set_agent_params_other_keys_work_on_mix_area(corridor_scenario):
    scenario = _mix_scenario(corridor_scenario)
    scenario.set_initial_count(0, 7)
    assert scenario.start_areas[KEY]["initial"] == {"number": 7}
