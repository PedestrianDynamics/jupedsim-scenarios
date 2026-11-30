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


@pytest.mark.parametrize(
    "field,spec,path,reason",
    [
        ("radius", None, "agent_profiles.a", "radius is missing and has no agent default"),
        (
            "desired_speed",
            {"mean": 1.3, "distribution": "uniform"},
            "agent_profiles.a.desired_speed.distribution",
            "must be one of constant, gaussian",
        ),
        (
            "desired_speed",
            {"mean": float("nan"), "distribution": "constant"},
            "agent_profiles.a.desired_speed.mean",
            "must be a number",
        ),
        (
            "radius",
            {"mean": -0.2, "distribution": "constant"},
            "agent_profiles.a.radius.mean",
            "must be positive",
        ),
        (
            "radius",
            {"mean": 0.0, "distribution": "constant"},
            "agent_profiles.a.radius.mean",
            "must be positive",
        ),
        (
            "desired_speed",
            {"mean": 0.0, "distribution": "constant"},
            "agent_profiles.a.desired_speed.mean",
            "must be positive",
        ),
        (
            "desired_speed",
            {"mean": 1.3, "std": -0.1, "distribution": "gaussian"},
            "agent_profiles.a.desired_speed.std",
            "must be at least 0",
        ),
    ],
)
def test_profile_values_rejected(field, spec, path, reason):
    """A profile has radius and desired speed, each constant or gaussian with
    a finite mean above 0 and a std of at least 0; else the set-up fails."""
    with pytest.raises(ScenarioFormatError) as excinfo:
        _set_up(_profile_document(field, spec))
    assert excinfo.value.path == path
    assert str(excinfo.value) == f"{path}: {reason}"


@pytest.mark.parametrize("field", ["radius", "desired_speed"])
@pytest.mark.parametrize("value", [0.0, -0.1])
def test_agent_default_values_rejected(field, value):
    """An agent default radius or desired speed must be above 0."""
    data = _profile_document(field, {"mean": 1.0, "distribution": "constant"})
    data["start_areas"]["hall"].pop("profiles")
    data["model"]["agent_defaults"] = {"radius": 0.2, "desired_speed": 1.2, field: value}
    with pytest.raises(ScenarioFormatError) as excinfo:
        _set_up(data)
    path = f"model.agent_defaults.{field}"
    assert str(excinfo.value) == f"{path}: must be positive"


def test_empty_profile_list_rejected():
    """A start area that declares a mix names at least one profile."""
    data = _profile_document("radius", {"mean": 0.2, "distribution": "constant"})
    data["start_areas"]["hall"]["profiles"] = []
    with pytest.raises(ScenarioFormatError) as excinfo:
        _set_up(data)
    assert str(excinfo.value) == "start_areas.hall.profiles: must have at least 1 item(s)"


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
