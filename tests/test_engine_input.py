"""Translation of scenario format v3 into the engine's input dictionary."""

from __future__ import annotations

import copy
import json

import pytest
from format_helpers import read_valid
from shapely import contains_xy
from shapely import wkt as shapely_wkt
from shapely.geometry import Polygon

from jupedsim_scenarios import Scenario, run_scenario
from jupedsim_scenarios.engine_input import engine_ids, to_engine_input
from jupedsim_scenarios.format_v3 import MODEL_TYPES, ScenarioFormatError
from jupedsim_scenarios.population import resolve_groups, validate_population
from jupedsim_scenarios.runner import _MODEL_BUILDERS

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


def translate(data):
    """The engine dictionary, the WKT and the id map of a document."""
    engine, wkt = to_engine_input(data)
    return engine, wkt, engine_ids(data)


def sim_params(engine):
    return engine["config"]["simulation_settings"]["simulationParams"]


def test_density_rounds_ties_to_even():
    engine, _, ids = translate(corridor(initial={"density": 0.025}))
    assert engine["distributions"][ids["start_areas", "hall"]]["parameters"]["number"] == 2


def test_density_without_agents_is_rejected():
    with pytest.raises(ScenarioFormatError) as excinfo:
        to_engine_input(corridor(initial={"density": 0.001}))
    assert excinfo.value.path == "start_areas.hall.initial.density"


def test_unreferenced_waypoint_is_dropped():
    data = read_valid("waiting_corridor")
    data["routes"] = {}
    data["start_areas"]["hall"].pop("routes")
    engine, _ = to_engine_input(data)
    assert engine["checkpoints"] == {}


def test_referenced_waypoint_becomes_a_checkpoint_with_its_wait():
    engine, _, ids = translate(read_valid("waiting_corridor"))
    desk = engine["checkpoints"][ids["waypoints", "desk"]]
    assert desk["waiting_time"] == 5.0
    assert desk["waiting_time_distribution"] == "constant"
    sequence = [ids["waypoints", "desk"], ids["exits", "main"]]
    assert engine["journeys_v2"] == [{"id": ids["routes", "r"], "sequence": sequence}]
    weights = engine["distributions"][ids["start_areas", "hall"]]["journey_weights"]
    assert weights == [{"journey_id": ids["routes", "r"], "weight": 1.0}]


def test_arrivals_become_a_schedule_and_initial_stays_separate():
    engine, _, ids = translate(read_valid("two_windows"))
    p = engine["distributions"][ids["start_areas", "source"]]["parameters"]
    assert [w["number"] for w in p["flow_schedule"]] == [5, 5]
    assert p.get("initial_number", 0) == 0
    assert p["use_flow_spawning"] is True


def test_strict_stays_on_its_own_window():
    data = read_valid("two_windows")
    data["start_areas"]["source"]["arrivals"][0]["strict"] = True
    engine, _, ids = translate(data)
    p = engine["distributions"][ids["start_areas", "source"]]["parameters"]
    assert [w.get("strict", False) for w in p["flow_schedule"]] == [True, False]
    assert "strict_spawning" not in p


def test_initial_with_arrivals_maps_to_initial_number_only():
    data = read_valid("two_windows")
    data["start_areas"]["source"]["initial"] = {"number": 3}
    engine, _, ids = translate(data)
    params = engine["distributions"][ids["start_areas", "source"]]["parameters"]
    assert params["initial_number"] == 3


def test_initial_and_arrivals_both_reach_the_run():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    data["start_areas"]["source"]["initial"] = {"number": 3}
    result = run_scenario(Scenario(raw=data), seed=1)
    try:
        assert result.total_agents == 13
        assert result.trajectory_dataframe()["id"].nunique() == 13
    finally:
        result.cleanup()


def test_two_routes_keep_their_weights():
    data = corridor(routes={"r": {"targets": ["main"]}, "q": {"targets": ["desk", "main"]}})
    data["start_areas"]["hall"]["routes"] = [
        {"route": "r", "weight": 3}, {"route": "q", "weight": 1}
    ]
    engine, _, ids = translate(data)
    weights = engine["distributions"][ids["start_areas", "hall"]]["journey_weights"]
    assert weights == [
        {"journey_id": ids["routes", "r"], "weight": 3},
        {"journey_id": ids["routes", "q"], "weight": 1},
    ]


def test_max_throughput_on_an_exit_and_a_waypoint():
    data = corridor()
    data["exits"]["main"]["max_throughput"] = 2.0
    del data["waypoints"]["desk"]["waiting_time"]
    data["waypoints"]["desk"]["max_throughput"] = 0.5
    engine, _, ids = translate(data)
    exit_ = engine["exits"][ids["exits", "main"]]
    desk = engine["checkpoints"][ids["waypoints", "desk"]]
    assert (exit_["enable_throughput_throttling"], exit_["max_throughput"]) == (True, 2.0)
    assert (desk["enable_throughput_throttling"], desk["max_throughput"]) == (True, 0.5)


def test_exit_without_limit_is_not_throttled():
    engine, _, ids = translate(corridor())
    exit_ = engine["exits"][ids["exits", "main"]]
    assert exit_["enable_throughput_throttling"] is False


def test_gaussian_waiting_time_keeps_its_std():
    data = corridor()
    data["waypoints"]["desk"]["waiting_time"] = {"distribution": "gaussian", "mean": 4, "std": 1.5}
    engine, _, ids = translate(data)
    desk = engine["checkpoints"][ids["waypoints", "desk"]]
    assert desk["waiting_time"] == 4
    assert desk["waiting_time_distribution"] == "gaussian"
    assert desk["waiting_time_std"] == 1.5


def test_waiting_time_without_std_is_written_as_zero():
    engine, _, ids = translate(corridor())
    assert engine["checkpoints"][ids["waypoints", "desk"]]["waiting_time_std"] == 0.0


def test_premovement_gets_its_five_engine_keys():
    data = corridor()
    data["start_areas"]["hall"]["premovement"] = {
        "distribution": "gamma", "a": 2.0, "b": 15.0, "seed": 7
    }
    engine, _, ids = translate(data)
    params = engine["distributions"][ids["start_areas", "hall"]]["parameters"]
    assert {k: v for k, v in params.items() if "premovement" in k} == {
        "use_premovement": True,
        "premovement_distribution": "gamma",
        "premovement_param_a": 2.0,
        "premovement_param_b": 15.0,
        "premovement_seed": 7,
    }


def radius_only_corridor(**defaults):
    data = corridor(model={"type": "CollisionFreeSpeedModel", "agent_defaults": defaults})
    data["agent_profiles"] = {"p": {"radius": {"distribution": "constant", "mean": 0.2}}}
    data["start_areas"]["hall"]["profiles"] = [{"profile": "p", "share": 1}]
    return data


def test_profile_gap_is_filled_from_agent_defaults():
    data = radius_only_corridor(desired_speed=1.1)
    engine, _, ids = translate(data)
    validate_population(engine)
    profile = engine["population_profiles"][ids["profiles", "p"]]
    assert profile["desired_speed"] == {"distribution": "constant", "mean": 1.1}
    assert "desired_speed" not in sim_params(engine)


def test_profile_with_a_gap_runs_to_success():
    pytest.importorskip("jupedsim")
    result = run_scenario(Scenario(raw=radius_only_corridor(desired_speed=1.1)), seed=1)
    try:
        assert result.success
        assert result.total_agents == 10
    finally:
        result.cleanup()


def defaults_only_corridor():
    return corridor(
        model={
            "type": "CollisionFreeSpeedModel",
            "agent_defaults": {"radius": 0.25, "desired_speed": 0.9},
        }
    )


def test_agent_defaults_apply_to_a_start_area_without_profiles():
    engine, _, ids = translate(defaults_only_corridor())
    params = engine["distributions"][ids["start_areas", "hall"]]["parameters"]
    assert params["radius"] == 0.25
    assert params["desired_speed"] == 0.9


def test_agent_defaults_reach_the_agents_of_a_start_area_without_profiles():
    pytest.importorskip("jupedsim")
    from jupedsim_scenarios import ScenarioRunner
    from jupedsim_scenarios.direct_steering_runtime import get_agent_desired_speed

    with ScenarioRunner(Scenario(raw=defaults_only_corridor()), seed=1) as runner:
        speeds = {get_agent_desired_speed(agent) for agent in runner.agents()}
        radii = set(runner._agent_radii.values())
    assert speeds == {0.9}
    assert radii == {0.25}


def test_profile_gap_without_default_is_rejected():
    with pytest.raises(ScenarioFormatError, match="desired_speed") as excinfo:
        to_engine_input(radius_only_corridor())
    assert excinfo.value.path == "agent_profiles.p"


@pytest.mark.parametrize("key", ["min", "max", "a", "b"])
def test_profile_distribution_keys_the_engine_would_ignore_are_rejected(key):
    data = radius_only_corridor(desired_speed=1.1)
    data["agent_profiles"]["p"]["radius"] = {
        "distribution": "gaussian", "mean": 0.2, "std": 0.02, key: 0.1
    }
    with pytest.raises(ScenarioFormatError, match="unknown key") as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == f"agent_profiles.p.radius.{key}"


def test_several_regions_are_not_supported_yet():
    with pytest.raises(
        ScenarioFormatError, match="several regions and connectors are not supported yet"
    ) as excinfo:
        to_engine_input(read_valid("staircase"))
    assert excinfo.value.path == "geometry"


def test_model_parameters_get_their_engine_names():
    data = corridor(
        model={
            "type": "GeneralizedCentrifugalForceModel",
            "parameters": {"strength_neighbor_repulsion": 0.4},
            "agent_defaults": {"mass": 70},
        }
    )
    engine, _ = to_engine_input(data)
    sim = sim_params(engine)
    assert sim["gcfm_strength_neighbor_repulsion"] == 0.4
    assert sim["mass"] == 70
    assert sim["model_type"] == "GeneralizedCentrifugalForceModel"


def test_unknown_model_parameter_is_rejected():
    data = corridor(model={"type": "SocialForceModel", "parameters": {"nope": 1}})
    with pytest.raises(ScenarioFormatError) as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == "model.parameters.nope"


def test_simulation_settings_are_carried():
    engine, _ = to_engine_input(read_valid("waiting_corridor"))
    sim = sim_params(engine)
    assert sim["dt"] == 0.01
    assert sim["max_simulation_time"] == 200.0
    assert engine["config"]["simulation_settings"]["baseSeed"] == 1


@pytest.mark.parametrize("v3_name", MODEL_TYPES)
def test_model_type_names_round_trip(v3_name):
    data = corridor(model={"type": v3_name})
    engine, _ = to_engine_input(data)
    engine_name = sim_params(engine)["model_type"]
    assert engine_name in _MODEL_BUILDERS
    assert type(_MODEL_BUILDERS[engine_name]({})).__name__ == v3_name


def test_every_engine_model_is_reachable():
    reached = {
        sim_params(to_engine_input(corridor(model={"type": name}))[0])["model_type"]
        for name in MODEL_TYPES
    }
    assert reached == set(_MODEL_BUILDERS)


def test_zone_without_boundary_takes_the_region_boundary():
    data = corridor(zones={"slow": {"region": "floor", "speed_factor": 0.5}})
    engine, _, ids = translate(data)
    zone = engine["zones"][ids["zones", "slow"]]
    assert zone["speed_factor"] == 0.5
    assert Polygon(zone["coordinates"]).equals(Polygon(WHOLE_REGION))


def test_profiles_become_a_mix_the_engine_accepts():
    data = corridor(
        agent_profiles={
            "slow": {"radius": {"distribution": "constant", "mean": 0.2},
                     "desired_speed": {"distribution": "constant", "mean": 0.9}},
            "fast": {"radius": {"distribution": "constant", "mean": 0.25},
                     "desired_speed": {"distribution": "gaussian", "mean": 1.5, "std": 0.2}},
        }
    )
    data["start_areas"]["hall"]["profiles"] = [
        {"profile": "slow", "share": 0.6},
        {"profile": "fast", "share": 0.4},
    ]
    engine, _, ids = translate(data)
    validate_population(engine)
    params = engine["distributions"][ids["start_areas", "hall"]]["parameters"]
    mix = params["population_mix"]
    slow, fast = ids["profiles", "slow"], ids["profiles", "fast"]
    assert mix == [{"profile": slow, "share": 60}, {"profile": fast, "share": 40}]
    groups = resolve_groups(mix, engine["population_profiles"])
    assert [g["share"] for g in groups] == [60, 40]
    assert groups[1]["v0_std"] == 0.2


def test_profile_share_below_one_percent_is_rejected():
    data = corridor(
        agent_profiles={
            name: {"radius": {"distribution": "constant", "mean": 0.2},
                   "desired_speed": {"distribution": "constant", "mean": 1.2}}
            for name in ("a", "b")
        }
    )
    data["start_areas"]["hall"]["profiles"] = [
        {"profile": "a", "share": 1000}, {"profile": "b", "share": 1}
    ]
    with pytest.raises(ScenarioFormatError) as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == "start_areas.hall.profiles[1].share"


def test_editor_content_is_not_passed_on():
    data = corridor(editor={"marker_xyz": {"colour": "red"}})
    engine, wkt = to_engine_input(data)
    assert "marker_xyz" not in repr(engine) + wkt
    assert "editor" not in engine


def test_separate_areas_of_one_target_point_to_plan_b():
    data = corridor()
    data["exits"]["main"]["areas"].append(
        {"region": "floor", "boundary": [[0, 2], [1, 2], [1, 3], [0, 3]]}
    )
    with pytest.raises(
        ScenarioFormatError, match="several separate areas of one target are not supported yet"
    ) as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == "exits.main"


def test_touching_areas_are_merged_into_one_polygon():
    data = corridor()
    data["exits"]["main"]["areas"] = [
        {"region": "floor", "boundary": [[18, 2], [19, 2], [19, 3], [18, 3]]},
        {"region": "floor", "boundary": [[19, 2], [20, 2], [20, 3], [19, 3]]},
    ]
    engine, _, ids = translate(data)
    merged = Polygon(engine["exits"][ids["exits", "main"]]["coordinates"])
    assert merged.equals(Polygon([[18, 2], [20, 2], [20, 3], [18, 3]]))


@pytest.mark.parametrize("routed", [False, True], ids=["unrouted", "closed_route"])
def test_scenario_without_an_exit_is_not_supported_yet(routed):
    data = corridor(routes={"r": {"targets": ["desk"]}})
    data.pop("exits")
    if not routed:
        data.pop("routes")
        data["start_areas"]["hall"].pop("routes")
    with pytest.raises(
        ScenarioFormatError, match="a scenario without an exit is not supported yet"
    ) as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == "exits"


def test_too_many_agents_name_the_start_area():
    pytest.importorskip("jupedsim")
    data = read_valid("waiting_corridor")
    data["start_areas"]["hall"]["initial"] = {"number": 500}
    with pytest.raises(Exception, match="Start area 'hall': requested 500 agents"):
        run_scenario(Scenario(raw=data), seed=1)


def test_closed_route_is_rejected():
    data = corridor(routes={"r": {"targets": ["desk"]}})
    with pytest.raises(
        ScenarioFormatError, match="a route that does not end in an exit is not supported yet"
    ) as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == "routes.r"


@pytest.mark.parametrize(
    "targets", [["desk", "desk", "main"], ["desk", "w2", "desk", "main"]], ids=["twice", "loop"]
)
def test_target_twice_in_one_route_is_rejected(targets):
    data = corridor(routes={"r": {"targets": targets}})
    data["waypoints"]["w2"] = {
        "areas": [{"region": "floor", "boundary": [[13, 1], [14, 1], [14, 4], [13, 4]]}]
    }
    with pytest.raises(
        ScenarioFormatError, match="a target that appears twice in one route is not supported yet"
    ) as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == "routes.r"


def test_exit_before_the_end_of_a_route_is_rejected():
    data = corridor(routes={"r": {"targets": ["main", "desk", "main"]}})
    with pytest.raises(ScenarioFormatError, match="an exit must be the last target") as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == "routes.r.targets[0]"


def test_per_agent_field_under_parameters_names_agent_defaults():
    data = corridor(model={"type": "CollisionFreeSpeedModel", "parameters": {"time_gap": 1.0}})
    with pytest.raises(ScenarioFormatError, match="model.agent_defaults") as excinfo:
        to_engine_input(data)
    assert excinfo.value.path == "model.parameters.time_gap"


def test_model_level_parameter_under_agent_defaults_names_parameters():
    model = {"type": "SocialForceModel", "agent_defaults": {"body_force": 1000.0}}
    with pytest.raises(ScenarioFormatError, match="model.parameters") as excinfo:
        to_engine_input(corridor(model=model))
    assert excinfo.value.path == "model.agent_defaults.body_force"


def test_ids_are_numbered_per_section_in_document_order():
    data = corridor(zones={"slow": {"region": "floor", "speed_factor": 0.5}})
    ids = engine_ids(data)
    assert ids == {
        ("start_areas", "hall"): "jps-distributions_0",
        ("exits", "main"): "jps-exits_0",
        ("waypoints", "desk"): "jps-checkpoints_0",
        ("zones", "slow"): "jps-zones_0",
        ("routes", "r"): "jps-journeys_0",
    }


def test_unreferenced_waypoint_gets_no_id():
    data = read_valid("waiting_corridor")
    data["routes"] = {}
    data["start_areas"]["hall"].pop("routes")
    assert ("waypoints", "desk") not in engine_ids(data)


def test_a_start_area_and_a_zone_may_share_an_id():
    data = corridor(zones={"hall": {"region": "floor", "speed_factor": 0.5}})
    engine, _, ids = translate(data)
    assert ids["start_areas", "hall"] != ids["zones", "hall"]
    assert ids["zones", "hall"] in engine["zones"]


def test_v3_ids_do_not_leak_into_the_engine_input():
    data = corridor(
        zones={"slow": {"region": "floor", "speed_factor": 0.5}},
        agent_profiles={
            "adult": {"radius": {"distribution": "constant", "mean": 0.2},
                      "desired_speed": {"distribution": "constant", "mean": 1.2}}
        },
    )
    data["start_areas"]["hall"]["profiles"] = [{"profile": "adult", "share": 1}]
    renamed = (
        json.dumps(data)
        .replace('"hall"', '"lobby_1"').replace('"main"', '"door"').replace('"desk"', '"counter"')
        .replace('"slow"', '"crawl"').replace('"adult"', '"grown_up"').replace('"r"', '"path"')
    )
    other = json.loads(renamed)
    assert other != data
    assert to_engine_input(data) == to_engine_input(other)


def test_input_document_is_left_untouched():
    data = read_valid("waiting_corridor")
    before = copy.deepcopy(data)
    to_engine_input(data)
    assert data == before


def test_walkable_area_is_the_region_with_its_holes():
    data = corridor()
    data["geometry"]["regions"][0]["holes"] = [[[8, 1], [9, 1], [9, 2], [8, 2]]]
    data["start_areas"]["hall"]["boundary"] = [[1, 1], [4, 1], [4, 4], [1, 4]]
    _, wkt = to_engine_input(data)
    area = shapely_wkt.loads(wkt)
    assert area.area == pytest.approx(99.0)


# --- runs the engine on the translation ------------------------------------


def build_scenario(name):
    return Scenario(raw=read_valid(name))


def waiting_seconds_at_desk(result):
    df = result.trajectory_dataframe()
    desk = Polygon([[9, 1], [11, 1], [11, 4], [9, 4]])
    df["inside"] = contains_xy(desk, df["x"].to_numpy(), df["y"].to_numpy())
    return df.groupby("id")["inside"].sum() / result.frame_rate


def test_waiting_corridor_runs_to_the_exit():
    pytest.importorskip("jupedsim")
    result = run_scenario(build_scenario("waiting_corridor"), seed=1)
    try:
        assert result.success
        assert result.total_agents == 10
    finally:
        result.cleanup()


def test_agents_wait_at_the_desk():
    pytest.importorskip("jupedsim")
    result = run_scenario(build_scenario("waiting_corridor"), seed=1)
    try:
        seconds = waiting_seconds_at_desk(result)
        assert len(seconds) == 10
        assert (seconds >= 5.0).all()
    finally:
        result.cleanup()


def test_two_windows_runs_with_all_arrivals():
    pytest.importorskip("jupedsim")
    scenario = build_scenario("two_windows")
    result = run_scenario(scenario, seed=1)
    try:
        assert result.success
        assert result.total_agents == 10
    finally:
        result.cleanup()
