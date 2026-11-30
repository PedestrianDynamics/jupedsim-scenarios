"""``Scenario`` holds a format v3 document and edits it through its setters."""

from __future__ import annotations

import copy
import json
import pathlib

import pytest
from format_helpers import FORMAT_DIR, read_valid
from shapely import contains_xy
from shapely.geometry import Polygon

from jupedsim_scenarios import (
    Scenario,
    ScenarioFormatError,
    load_scenario,
    run_scenario,
    save_scenario,
    validate,
)
from jupedsim_scenarios.agents import _sampling_params
from jupedsim_scenarios.model import _translate_model
from jupedsim_scenarios.population import GROUPS_KEY

VALID_DIR = FORMAT_DIR / "valid"
LEGACY = pathlib.Path(__file__).parent / "legacy_inputs"


def test_load_validate_roundtrip(tmp_path):
    scenario = load_scenario(VALID_DIR / "waiting_corridor.json")
    save_scenario(scenario, tmp_path / "scenario.json")
    assert json.loads((tmp_path / "scenario.json").read_text()) == scenario.raw


def test_editor_section_survives_a_roundtrip(tmp_path):
    data = read_valid("waiting_corridor")
    data["editor"] = {"circles": {"desk": {"center": [10, 2.5], "radius": 1}}, "zoom": 2}
    path = tmp_path / "in.json"
    path.write_text(json.dumps(data))
    scenario = load_scenario(path)
    scenario.set_initial_count("hall", 12)
    save_scenario(scenario, tmp_path / "out.json")
    assert json.loads((tmp_path / "out.json").read_text())["editor"] == data["editor"]


def test_loading_an_old_file_names_the_app_importer():
    with pytest.raises(ScenarioFormatError, match="web app"):
        load_scenario(LEGACY / "waiting-stage-corridor")


def test_setters_keep_the_document_valid(corridor_v3):
    corridor_v3.set_initial_count("hall", 25)
    corridor_v3.set_arrivals("hall", [{"start": 0, "end": 10, "number": 5}])
    corridor_v3.set_waypoint_waiting_time("desk", 8.0)
    validate(corridor_v3.raw)
    assert corridor_v3.raw["start_areas"]["hall"]["initial"] == {"number": 25}
    assert corridor_v3.raw["waypoints"]["desk"]["waiting_time"]["mean"] == 8.0


def test_set_arrivals_keeps_the_initial_population(corridor_v3):
    corridor_v3.set_arrivals(
        "hall",
        [{"start": 65, "end": 70, "number": 5}, {"start": 0, "end": 5, "number": 5}],
    )
    area = corridor_v3.raw["start_areas"]["hall"]
    assert area["initial"] == {"number": 10}
    assert [w["start"] for w in area["arrivals"]] == [0, 65]


def test_set_arrivals_rejects_a_window_after_max_time(corridor_v3):
    corridor_v3.max_simulation_time = 60.0
    before = copy.deepcopy(corridor_v3.raw)
    with pytest.raises(ScenarioFormatError, match="max_time") as excinfo:
        corridor_v3.set_arrivals("hall", [{"start": 60, "end": 70, "number": 5}])
    assert excinfo.value.path == "start_areas.hall.arrivals[0]"
    assert corridor_v3.raw == before


def test_set_arrivals_rejects_overlapping_windows(corridor_v3):
    before = copy.deepcopy(corridor_v3.raw)
    with pytest.raises(ScenarioFormatError, match="overlaps") as excinfo:
        corridor_v3.set_arrivals(
            "hall",
            [{"start": 0, "end": 10, "number": 5}, {"start": 5, "end": 15, "number": 5}],
        )
    assert excinfo.value.path == "start_areas.hall.arrivals[1]"
    assert corridor_v3.raw == before


def test_add_start_area_defaults_to_the_only_region(corridor_v3):
    area_id = corridor_v3.add_start_area([(1, 1), (3, 1), (3, 3), (1, 3)], number=4)
    area = corridor_v3.raw["start_areas"][area_id]
    assert area["region"] == "floor"
    assert area["boundary"] == [[1, 1], [3, 1], [3, 3], [1, 3]]
    assert area["initial"] == {"number": 4}
    validate(corridor_v3.raw)


def test_add_start_area_rejects_an_unknown_region(corridor_v3):
    with pytest.raises(KeyError, match="upper"):
        corridor_v3.add_start_area([(1, 1), (3, 1), (3, 3)], region="upper")


def test_targets_share_one_namespace(corridor_v3):
    with pytest.raises(ValueError, match="already exists"):
        corridor_v3.add_exit([(0, 0), (1, 0), (1, 1)], key="desk")


def test_generated_ids_follow_the_section(corridor_v3):
    assert corridor_v3.add_exit([(0, 0), (1, 0), (1, 1)]) == "exit_0"
    assert corridor_v3.add_waypoint([(0, 0), (1, 0), (1, 1)]) == "waypoint_0"
    assert corridor_v3.add_zone([(0, 0), (1, 0), (1, 1)]) == "zone_0"
    assert corridor_v3.add_start_area([(1, 1), (2, 1), (2, 2)]) == "start_area_0"


def test_removing_a_routed_target_is_refused(corridor_v3):
    with pytest.raises(ValueError, match="routes"):
        corridor_v3.remove_waypoint("desk")
    assert "desk" in corridor_v3.waypoints


def test_regions_and_walkable_polygon(corridor_v3):
    assert list(corridor_v3.regions) == ["floor"]
    assert corridor_v3.walkable_polygon.area == pytest.approx(100.0)


def test_walkable_polygon_needs_a_single_region():
    scenario = Scenario(raw=read_valid("staircase"))
    assert len(scenario.regions) == 3
    with pytest.raises(ValueError, match="exactly one region"):
        _ = scenario.walkable_polygon


def test_settings_are_backed_by_the_document(corridor_v3):
    corridor_v3.seed = 9
    corridor_v3.max_simulation_time = 30
    assert corridor_v3.raw["simulation"]["seed"] == 9
    assert corridor_v3.raw["simulation"]["max_time"] == 30
    assert corridor_v3.sim_params["max_time"] == 30
    with pytest.raises(TypeError):
        corridor_v3.sim_params["dt"] = 1.0  # type: ignore[index]


@pytest.mark.parametrize("value", [-1, 2**31, 1.5, True, "1"])
def test_seed_setter_rejects_a_seed_the_format_does_not_allow(corridor_v3, value):
    with pytest.raises(ValueError, match="seed"):
        corridor_v3.seed = value
    assert corridor_v3.seed == 1


def test_seed_setter_accepts_the_largest_seed(corridor_v3):
    corridor_v3.seed = 2**31 - 1
    validate(corridor_v3.raw)


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_setters_reject_non_finite_numbers(corridor_v3, value):
    with pytest.raises(ValueError):
        corridor_v3.max_simulation_time = value
    with pytest.raises(ValueError):
        corridor_v3.set_model_params(time_gap=value)
    with pytest.raises(ValueError):
        corridor_v3.set_agent_params("hall", radius=value)
    with pytest.raises(ValueError):
        corridor_v3.set_waypoint_waiting_time("desk", value)


def test_set_model_params_writes_the_model_section(corridor_v3):
    corridor_v3.model_type = "CollisionFreeSpeedModelTordeux2016"
    corridor_v3.set_model_params(time_gap=1.2, strength_neighbor_repulsion=3.0)
    model = corridor_v3.raw["model"]
    assert model["agent_defaults"] == {"time_gap": 1.2}
    assert model["parameters"] == {"strength_neighbor_repulsion": 3.0}


def test_set_model_params_rejects_another_models_parameter(corridor_v3):
    with pytest.raises(TypeError, match="body_force"):
        corridor_v3.set_model_params(body_force=1.0)


def test_switching_the_model_drops_parameters_it_does_not_know(corridor_v3):
    corridor_v3.model_type = "SocialForceModel"
    corridor_v3.set_model_params(body_force=1000.0)
    corridor_v3.model_type = "CollisionFreeSpeedModel"
    assert corridor_v3.raw["model"].get("parameters", {}) == {}
    validate(corridor_v3.raw)


def test_switching_the_model_moves_parameters_to_their_section(corridor_v3):
    corridor_v3.model_type = "CollisionFreeSpeedModelTordeux2016"
    corridor_v3.set_model_params(strength_neighbor_repulsion=3.0)
    corridor_v3.model_type = "CollisionFreeSpeedModel"
    model = corridor_v3.raw["model"]
    assert model.get("parameters", {}) == {}
    assert model["agent_defaults"]["strength_neighbor_repulsion"] == 3.0
    _translate_model(corridor_v3.raw)


def test_gaussian_without_std_keeps_the_document_valid(corridor_v3):
    corridor_v3.set_agent_params("hall", radius_distribution="gaussian")
    validate(corridor_v3.raw)


def _engine_group(scenario, area_id):
    """The radius and speed group the agents of a single-profile start area are drawn from."""
    area = scenario.raw["start_areas"][area_id]
    (group,) = _sampling_params(scenario.raw, area_id, area)[GROUPS_KEY]
    return group


def test_set_agent_params_writes_only_the_named_field(corridor_v3):
    corridor_v3.raw["model"]["agent_defaults"] = {"desired_speed": 1.3}
    corridor_v3.set_agent_params("hall", radius=0.25)
    (profile,) = corridor_v3.raw["agent_profiles"].values()
    assert profile == {"radius": {"distribution": "constant", "mean": 0.25}}
    corridor_v3.raw["model"]["agent_defaults"]["desired_speed"] = 1.1
    assert _engine_group(corridor_v3, "hall")["v0"] == 1.1


def test_set_agent_params_follows_agent_defaults_added_later(corridor_v3):
    corridor_v3.set_agent_params("hall", radius=0.25)
    (profile,) = corridor_v3.raw["agent_profiles"].values()
    assert profile == {"radius": {"distribution": "constant", "mean": 0.25}}
    assert _engine_group(corridor_v3, "hall")["v0"] == 1.2
    corridor_v3.raw["model"]["agent_defaults"]["desired_speed"] = 0.6
    assert _engine_group(corridor_v3, "hall")["v0"] == 0.6
    validate(corridor_v3.raw)


@pytest.mark.parametrize("seed", [-1, 2**31, 1.5, True])
def test_run_scenario_checks_the_seed_argument(corridor_v3, seed):
    with pytest.raises(ValueError, match="seed must be an integer from 0 to 2147483647"):
        run_scenario(corridor_v3, seed=seed)


def test_set_agent_params_without_arguments_changes_nothing(corridor_v3):
    before = copy.deepcopy(corridor_v3.raw)
    corridor_v3.set_agent_params("hall")
    assert corridor_v3.raw == before


def test_set_agent_params_copies_a_shared_profile():
    data = read_valid("waiting_corridor")
    data["agent_profiles"] = {"adult": {"radius": {"distribution": "constant", "mean": 0.2}}}
    data["model"]["agent_defaults"] = {"desired_speed": 1.3}
    hall = data["start_areas"]["hall"]
    hall["profiles"] = [{"profile": "adult", "share": 1}]
    data["start_areas"]["lobby"] = copy.deepcopy(hall)
    scenario = Scenario(raw=data)
    scenario.set_agent_params("hall", radius=0.3)
    profiles = scenario.raw["agent_profiles"]
    assert profiles["adult"] == {"radius": {"distribution": "constant", "mean": 0.2}}
    own = profiles[scenario.start_areas["hall"]["profiles"][0]["profile"]]
    assert own["radius"] == {"distribution": "constant", "mean": 0.3}
    assert scenario.start_areas["lobby"]["profiles"] == [{"profile": "adult", "share": 1}]
    validate(scenario.raw)


def test_set_agent_params_creates_a_profile_that_follows_the_agent_defaults(corridor_v3):
    corridor_v3.raw["model"]["agent_defaults"] = {"radius": 0.25, "desired_speed": 1.1}
    corridor_v3.set_agent_params("hall", desired_speed=0.9)
    profile = corridor_v3.raw["agent_profiles"]["hall"]
    assert profile == {"desired_speed": {"distribution": "constant", "mean": 0.9}}
    assert corridor_v3.start_areas["hall"]["profiles"] == [{"profile": "hall", "share": 1.0}]
    assert _engine_group(corridor_v3, "hall")["radius"] == 0.25


def test_scale_agents_scales_initial_and_windows(two_windows_scenario):
    two_windows_scenario.scale_agents(2)
    windows = two_windows_scenario.start_areas["source"]["arrivals"]
    assert [w["number"] for w in windows] == [10, 10]


def test_scale_agents_flow_stretches_the_windows(two_windows_scenario):
    two_windows_scenario.scale_agents(2, mode="flow")
    windows = two_windows_scenario.start_areas["source"]["arrivals"]
    assert [(w["start"], w["end"], w["number"]) for w in windows] == [
        (0, 10, 10),
        (130, 140, 10),
    ]


def test_copy_includes_the_editor_section(corridor_v3):
    corridor_v3.raw["editor"] = {"zoom": 2}
    clone = corridor_v3.copy()
    clone.raw["editor"]["zoom"] = 3
    assert corridor_v3.raw["editor"] == {"zoom": 2}


@pytest.mark.parametrize(
    "name",
    ["distributions", "add_distribution", "set_agent_count", "set_flow_schedule",
     "walkable_area_wkt", "list_distributions", "remove_distribution"],
)
def test_old_names_are_gone(corridor_v3, name):
    with pytest.raises(AttributeError):
        getattr(corridor_v3, name)


def test_waiting_corridor_agents_wait(corridor_v3):
    pytest.importorskip("jupedsim")
    # Each agent spends at least its wait inside the desk, counting the
    # walk through it after the wait, with isotropic repulsion in this
    # crowd. With JuPedSim's anisotropy 0.5 the agents already in the desk
    # push a newcomer back out of it during its wait.
    corridor_v3.raw["model"].setdefault("agent_defaults", {})["neighbor_repulsion_anisotropy"] = 0.0
    result = run_scenario(corridor_v3, seed=1)
    try:
        df = result.trajectory_dataframe()
        desk = Polygon([[9, 1], [11, 1], [11, 4], [9, 4]])
        df["inside"] = contains_xy(desk, df["x"].to_numpy(), df["y"].to_numpy())
        seconds = df.groupby("id")["inside"].sum() / result.frame_rate
        assert len(seconds) == 10
        assert (seconds >= 5.0).all()
    finally:
        result.cleanup()


def test_summary_names_start_areas_and_routes(corridor_v3):
    text = corridor_v3.summary()
    assert "hall: 10 agents" in text
    assert "r: desk -> main" in text
    assert "Start areas:   1" in text


def test_summary_names_the_scenario_by_the_path_it_was_loaded_from(monkeypatch):
    monkeypatch.chdir(FORMAT_DIR)
    scenario = load_scenario(pathlib.Path("valid") / "waiting_corridor.json")

    assert scenario.summary().splitlines()[0] == "Scenario: valid/waiting_corridor.json"


def test_errors_name_the_v3_id():
    pytest.importorskip("jupedsim")
    data = read_valid("waiting_corridor")
    del data["start_areas"]["hall"]["routes"]
    data["start_areas"]["hall"]["initial"] = {"number": 10000}
    with pytest.raises(Exception, match="hall") as excinfo:
        run_scenario(Scenario(raw=data), seed=1)
    assert "jps-distributions_0" not in str(excinfo.value)


def test_walkable_polygon_follows_the_document(corridor_v3):
    corridor_v3.raw["geometry"]["regions"][0]["boundary"] = [[0, 0], [5, 0], [5, 5], [0, 5]]
    assert corridor_v3.walkable_polygon.area == pytest.approx(25.0)


def test_max_simulation_time_setter_validates(corridor_v3):
    with pytest.raises(ValueError, match="max_simulation_time"):
        corridor_v3.max_simulation_time = 0
    with pytest.raises(ValueError, match="max_simulation_time"):
        corridor_v3.max_simulation_time = -1
