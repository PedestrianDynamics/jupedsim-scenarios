"""How the native engine sets up a v3 document: counts, profiles, model and errors."""

from __future__ import annotations

import copy

import pytest
from format_helpers import read_valid
from jupedsim.distributions import AgentNumberError
from shapely import contains_xy
from shapely.geometry import Polygon

from jupedsim_scenarios import Scenario, ScenarioRunner, agents, run_scenario
from jupedsim_scenarios.agents import _sampling_params
from jupedsim_scenarios.format_v3 import MODEL_TYPES, ScenarioFormatError
from jupedsim_scenarios.model import _MODEL_BUILDERS, ENGINE_MODEL_NAMES, _translate_model
from jupedsim_scenarios.population import GROUPS_KEY

pytest.importorskip("jupedsim")

WHOLE_REGION = [[0, 0], [20, 0], [20, 5], [0, 5]]


def corridor(**overrides):
    """The waiting_corridor fixture with a start area covering the whole region.

    Keys replace top-level keys; ``initial`` replaces the start area's.
    """
    data = copy.deepcopy(read_valid("waiting_corridor"))
    area = data["start_areas"]["hall"]
    area["boundary"] = WHOLE_REGION
    if "initial" in overrides:
        area["initial"] = overrides.pop("initial")
    data.update(overrides)
    return data


def initial_agents(data):
    """``(radius, desired speed)`` of every agent the set-up placed."""
    with ScenarioRunner(Scenario(raw=data), seed=1) as runner:
        agents = [(agent.state.radius, agent.state.desired_speed) for agent in runner.agents()]
        result = runner.result()
    result.cleanup()
    return agents


def set_up_error(data) -> ScenarioFormatError:
    with pytest.raises(ScenarioFormatError) as excinfo:
        initial_agents(data)
    return excinfo.value


# --- start areas -----------------------------------------------------------


def test_density_rounds_ties_to_even():
    # 0.025 agents per square metre on 100 square metres: 2.5 agents.
    assert len(initial_agents(corridor(initial={"density": 0.025}))) == 2


def test_density_without_agents_is_rejected():
    error = set_up_error(corridor(initial={"density": 0.001}))
    assert error.path == "start_areas.hall.initial.density"


def test_initial_and_arrivals_both_reach_the_run():
    data = read_valid("two_windows")
    data["start_areas"]["source"]["initial"] = {"number": 3}
    result = run_scenario(Scenario(raw=data), seed=1)
    try:
        assert result.total_agents == 13
        assert result.trajectory_dataframe()["id"].nunique() == 13
    finally:
        result.cleanup()


def test_too_many_agents_name_the_start_area():
    data = read_valid("waiting_corridor")
    data["start_areas"]["hall"]["initial"] = {"number": 500}
    with pytest.raises(
        Exception, match=r"start_areas\.hall: only \d+ of 500 agents could be placed"
    ):
        run_scenario(Scenario(raw=data), seed=1)


def test_a_placement_error_without_a_count_names_no_count(monkeypatch):
    def refuse(*args, **kwargs):
        raise AgentNumberError("JuPedSim could not place the agents")

    monkeypatch.setattr(agents, "_distribute_positions_by_number", refuse)
    with pytest.raises(ScenarioFormatError) as excinfo:
        run_scenario(Scenario(raw=read_valid("waiting_corridor")), seed=1)

    assert str(excinfo.value) == (
        "start_areas.hall: the 10 agents could not be placed; "
        "enlarge the start area or lower the number of agents"
    )


def test_a_start_area_and_a_zone_may_share_an_id():
    data = corridor(zones={"hall": {"region": "floor", "speed_factor": 0.5}})
    result = run_scenario(Scenario(raw=data), seed=1)
    try:
        assert result.success
        assert result.total_agents == 10
    finally:
        result.cleanup()


def test_input_document_is_left_untouched():
    data = read_valid("waiting_corridor")
    before = copy.deepcopy(data)
    result = run_scenario(Scenario(raw=data), seed=1)
    result.cleanup()
    assert data == before


# --- profiles and agent defaults -------------------------------------------


def radius_only_corridor(**defaults):
    data = corridor(model={"type": "CollisionFreeSpeedModel", "agent_defaults": defaults})
    data["agent_profiles"] = {"p": {"radius": {"distribution": "constant", "mean": 0.2}}}
    data["start_areas"]["hall"]["profiles"] = [{"profile": "p", "share": 1}]
    return data


def test_profile_gap_is_filled_from_agent_defaults():
    assert set(initial_agents(radius_only_corridor(desired_speed=1.1))) == {(0.2, 1.1)}


def test_profile_with_a_gap_runs_to_success():
    result = run_scenario(Scenario(raw=radius_only_corridor(desired_speed=1.1)), seed=1)
    try:
        assert result.success
        assert result.total_agents == 10
    finally:
        result.cleanup()


def test_agent_defaults_reach_the_agents_of_a_start_area_without_profiles():
    data = corridor(
        model={
            "type": "CollisionFreeSpeedModel",
            "agent_defaults": {"radius": 0.25, "desired_speed": 0.9},
        }
    )
    assert set(initial_agents(data)) == {(0.25, 0.9)}


def test_profile_gap_without_default_is_rejected():
    error = set_up_error(radius_only_corridor())
    assert error.path == "agent_profiles.p"
    assert "desired_speed" in str(error)


@pytest.mark.parametrize("key", ["min", "max", "a", "b"])
def test_profile_distribution_keys_the_engine_would_ignore_are_rejected(key):
    data = radius_only_corridor(desired_speed=1.1)
    data["agent_profiles"]["p"]["radius"] = {
        "distribution": "gaussian",
        "mean": 0.2,
        "std": 0.02,
        key: 0.1,
    }
    error = set_up_error(data)
    assert "unknown key" in str(error)
    assert error.path == f"agent_profiles.p.radius.{key}"


def _two_profiles(shares):
    profiles = {
        "slow": {
            "radius": {"distribution": "constant", "mean": 0.2},
            "desired_speed": {"distribution": "constant", "mean": 0.9},
        },
        "fast": {
            "radius": {"distribution": "constant", "mean": 0.25},
            "desired_speed": {"distribution": "gaussian", "mean": 1.5, "std": 0.2},
        },
    }
    data = corridor(agent_profiles=profiles)
    data["start_areas"]["hall"]["profiles"] = [
        {"profile": name, "share": share} for name, share in zip(profiles, shares, strict=True)
    ]
    return data


def test_profile_shares_become_whole_percentages():
    data = _two_profiles([0.6, 0.4])
    groups = _sampling_params(data, "hall", data["start_areas"]["hall"])[GROUPS_KEY]
    assert [(g["profile"], g["share"]) for g in groups] == [("slow", 60), ("fast", 40)]
    assert groups[1]["v0_std"] == 0.2


def test_profile_share_below_one_percent_is_rejected():
    error = set_up_error(_two_profiles([1000, 1]))
    assert error.path == "start_areas.hall.profiles[1].share"


# --- model -----------------------------------------------------------------


def test_model_parameters_get_their_engine_names():
    data = corridor(
        model={
            "type": "GeneralizedCentrifugalForceModel",
            "parameters": {"strength_neighbor_repulsion": 0.4},
            "agent_defaults": {"mass": 70},
        }
    )
    assert _translate_model(data) == {
        "model_type": "GeneralizedCentrifugalForceModel",
        "gcfm_strength_neighbor_repulsion": 0.4,
        "mass": 70,
    }


def test_unknown_model_parameter_is_rejected():
    error = set_up_error(corridor(model={"type": "SocialForceModel", "parameters": {"nope": 1}}))
    assert error.path == "model.parameters.nope"


def test_per_agent_field_under_parameters_names_agent_defaults():
    data = corridor(model={"type": "CollisionFreeSpeedModel", "parameters": {"time_gap": 1.0}})
    error = set_up_error(data)
    assert error.path == "model.parameters.time_gap"
    assert "model.agent_defaults" in str(error)


def test_model_level_parameter_under_agent_defaults_names_parameters():
    model = {"type": "SocialForceModel", "agent_defaults": {"body_force": 1000.0}}
    error = set_up_error(corridor(model=model))
    assert error.path == "model.agent_defaults.body_force"
    assert "model.parameters" in str(error)


@pytest.mark.parametrize("v3_name", MODEL_TYPES)
def test_model_type_names_round_trip(v3_name):
    engine_name = ENGINE_MODEL_NAMES[v3_name]
    assert engine_name in _MODEL_BUILDERS
    assert type(_MODEL_BUILDERS[engine_name]({})).__name__ == v3_name


def test_every_engine_model_is_reachable():
    assert {ENGINE_MODEL_NAMES[name] for name in MODEL_TYPES} == set(_MODEL_BUILDERS)


# --- routes ----------------------------------------------------------------


def test_exit_before_the_end_of_a_route_is_rejected():
    error = set_up_error(corridor(routes={"r": {"targets": ["main", "desk", "main"]}}))
    assert error.path == "routes.r.targets[0]"
    assert "an exit must be the last target" in str(error)


# --- runs ------------------------------------------------------------------


def build_scenario(name):
    return Scenario(raw=read_valid(name))


def waiting_seconds_at_desk(result):
    df = result.trajectory_dataframe()
    desk = Polygon([[9, 1], [11, 1], [11, 4], [9, 4]])
    df["inside"] = contains_xy(desk, df["x"].to_numpy(), df["y"].to_numpy())
    return df.groupby("id")["inside"].sum() / result.frame_rate


def test_waiting_corridor_runs_to_the_exit():
    result = run_scenario(build_scenario("waiting_corridor"), seed=1)
    try:
        assert result.success
        assert result.total_agents == 10
    finally:
        result.cleanup()


def test_agents_wait_at_the_desk():
    # Each agent spends at least its wait inside the desk, counting the
    # walk through it after the wait, with isotropic repulsion in this
    # crowd. With JuPedSim's anisotropy 0.5 the agents already in the desk
    # push a newcomer back out of it during its wait.
    data = read_valid("waiting_corridor")
    data["model"].setdefault("agent_defaults", {})["neighbor_repulsion_anisotropy"] = 0.0
    result = run_scenario(Scenario(raw=data), seed=1)
    try:
        seconds = waiting_seconds_at_desk(result)
        assert len(seconds) == 10
        assert (seconds >= 5.0).all()
    finally:
        result.cleanup()


def test_two_windows_runs_with_all_arrivals():
    result = run_scenario(build_scenario("two_windows"), seed=1)
    try:
        assert result.success
        assert result.total_agents == 10
    finally:
        result.cleanup()
