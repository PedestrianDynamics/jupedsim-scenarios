import copy
import json

import jsonschema
import pytest
from format_helpers import FORMAT_DIR, VALID, load_schema, read_invalid, read_valid

from jupedsim_scenarios import ScenarioFormatError, validate

EXPECTED_PATH = {
    "wrong_version": "format_version",
    "unknown_key": "simulation.max_tme",
    "missing_dt": "simulation.dt",
    "no_start_area": "start_areas",
    "start_area_empty": "start_areas.hall",
    "target_id_clash": "waypoints.main",
    "region_id_clash": "geometry.connectors.a",
    "dangling_route_target": "routes.r.targets[1]",
    "dangling_region": "exits.main.areas[0].region",
    "area_outside_region": "exits.main.areas[0].boundary",
    "wait_and_throughput": "waypoints.desk",
    "window_reversed": "start_areas.hall.arrivals[0]",
    "window_zero": "start_areas.hall.arrivals[0].number",
    "windows_overlap": "start_areas.hall.arrivals[1]",
    "window_after_max_time": "start_areas.hall.arrivals[1]",
    "exit_inside_route": "routes.r.targets[0]",
    "profile_with_bounds": "agent_profiles.adult.desired_speed.min",
    "profile_without_mean": "agent_profiles.adult.desired_speed.mean",
    "gaussian_without_std": "agent_profiles.adult.desired_speed.std",
    "unknown_distribution": "agent_profiles.adult.desired_speed.distribution",
    "not_finite": "geometry.regions.floor.height",
    "seed_too_large": "simulation.seed",
    "premovement_not_positive": "start_areas.hall.premovement.a",
    "premovement_uniform_reversed": "start_areas.hall.premovement",
    "profile_radius_zero": "agent_profiles.adult.radius.mean",
    "default_speed_zero": "model.agent_defaults.desired_speed",
    "profiles_empty": "start_areas.hall.profiles",
    "profile_listed_twice": "start_areas.hall.profiles[1].profile",
}

# Rejected by the validator only: the schema cannot express them.
CROSS_REFERENCE_ONLY = {
    "area_outside_region",
    "dangling_region",
    "dangling_route_target",
    "exit_inside_route",
    "not_finite",
    "premovement_uniform_reversed",
    "profile_listed_twice",
    "region_id_clash",
    "target_id_clash",
    "window_after_max_time",
    "window_reversed",
    "windows_overlap",
}


def _rejected(data: dict) -> ScenarioFormatError:
    with pytest.raises(ScenarioFormatError) as excinfo:
        validate(data)
    return excinfo.value


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.stem)
def test_valid_files_pass(path):
    validate(json.loads(path.read_text()))


@pytest.mark.parametrize("name,path", EXPECTED_PATH.items())
def test_invalid_files_fail_at_the_right_place(name, path):
    error = _rejected(read_invalid(name))
    assert error.path == path
    assert str(error).startswith(path)


def test_old_format_is_named_as_such():
    with pytest.raises(ScenarioFormatError, match="old scenario format.*web app"):
        validate(read_invalid("old_format"))


def test_old_format_gives_one_error_not_a_list():
    assert str(_rejected(read_invalid("old_format"))).count("\n") == 0


def test_wrong_version_names_the_supported_one():
    with pytest.raises(ScenarioFormatError, match="reads version 3"):
        validate(read_invalid("wrong_version"))


def test_area_partly_inside_its_region_is_accepted():
    data = read_valid("waiting_corridor")
    data["exits"]["main"]["areas"][0]["boundary"] = [[19, 2], [21, 2], [21, 3], [19, 3]]
    validate(data)


def test_window_with_zero_number_is_rejected_at_the_window():
    assert _rejected(read_invalid("window_zero")).path.endswith("arrivals[0].number")


def test_window_end_equal_to_start_is_rejected():
    data = read_valid("two_windows")
    window = data["start_areas"]["source"]["arrivals"][0]
    window["end"] = window["start"]
    assert _rejected(data).path == "start_areas.source.arrivals[0]"


def test_touching_windows_are_accepted():
    data = read_valid("two_windows")
    windows = data["start_areas"]["source"]["arrivals"]
    windows[1]["start"] = windows[0]["end"]
    validate(data)


def test_window_starting_at_max_time_is_rejected():
    data = read_valid("two_windows")
    data["simulation"]["max_time"] = 65.0
    error = _rejected(data)
    assert error.path == "start_areas.source.arrivals[1]"
    assert "max_time" in str(error)


def test_window_ending_after_max_time_is_accepted():
    data = read_valid("two_windows")
    data["simulation"]["max_time"] = 66.0
    validate(data)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_numbers_are_rejected(value):
    data = read_valid("waiting_corridor")
    data["exits"]["main"]["areas"][0]["boundary"][1][0] = value
    assert _rejected(data).path == "exits.main.areas[0].boundary[1]"
    data = read_valid("waiting_corridor")
    data["model"]["parameters"] = {"strength_neighbor_repulsion": value}
    assert _rejected(data).path == "model.parameters.strength_neighbor_repulsion"


def test_largest_seed_is_accepted():
    data = read_valid("waiting_corridor")
    data["simulation"]["seed"] = 2**31 - 1
    validate(data)


def test_connectors_are_addressed_by_id():
    data = read_valid("staircase")
    data["geometry"]["connectors"][1]["to"] = "nowhere"
    assert _rejected(data).path == "geometry.connectors.stair_upper.to"


def _with(name, mutate):
    data = copy.deepcopy(read_valid(name))
    mutate(data)
    return data


UNSUPPORTED = {
    "radius": (
        "staircase",
        lambda d: d["agent_profiles"]["adult"]["radius"].update(distribution="uniform"),
        "agent_profiles.adult.radius.distribution",
    ),
    "desired_speed": (
        "staircase",
        lambda d: d["agent_profiles"]["adult"]["desired_speed"].update(distribution="uniform"),
        "agent_profiles.adult.desired_speed.distribution",
    ),
    "other_profile_field": (
        "staircase",
        lambda d: d["agent_profiles"]["adult"].update(
            time_gap={"distribution": "gamma", "mean": 1.0}
        ),
        "agent_profiles.adult.time_gap.distribution",
    ),
    "waiting_time": (
        "waiting_corridor",
        lambda d: d["waypoints"]["desk"]["waiting_time"].update(distribution="uniform"),
        "waypoints.desk.waiting_time.distribution",
    ),
    "premovement": (
        "waiting_corridor",
        lambda d: d["start_areas"]["hall"].update(
            premovement={"distribution": "constant", "a": 1.0, "b": 2.0}
        ),
        "start_areas.hall.premovement.distribution",
    ),
}


@pytest.mark.parametrize("kind", UNSUPPORTED)
def test_unsupported_distribution_name_is_rejected(kind):
    name, mutate, path = UNSUPPORTED[kind]
    assert _rejected(_with(name, mutate)).path == path


def test_waiting_time_without_std_is_accepted():
    data = read_valid("waiting_corridor")
    data["waypoints"]["desk"]["waiting_time"] = {"distribution": "gaussian", "mean": 5.0}
    validate(data)


@pytest.mark.parametrize("key", ["min", "max", "a", "b"])
def test_waiting_time_bounds_are_rejected(key):
    data = read_valid("waiting_corridor")
    data["waypoints"]["desk"]["waiting_time"][key] = 1.0
    assert _rejected(data).path == f"waypoints.desk.waiting_time.{key}"


@pytest.mark.parametrize("family", ["gamma", "lognormal", "weibull", "uniform"])
def test_premovement_families_are_accepted(family):
    data = read_valid("waiting_corridor")
    data["start_areas"]["hall"]["premovement"] = {"distribution": family, "a": 2.0, "b": 15.0}
    validate(data)


PREMOVEMENT_RULES = [
    ("gamma", 0.0, 15.0, "a"),
    ("gamma", 2.0, -1.0, "b"),
    ("weibull", -1.0, 1.2, "a"),
    ("weibull", 139.0, 0.0, "b"),
    ("lognormal", 4.6, -0.1, "b"),
    ("uniform", -1.0, 60.0, "a"),
]


@pytest.mark.parametrize("family,a,b,key", PREMOVEMENT_RULES)
def test_premovement_parameter_out_of_range_is_rejected(family, a, b, key):
    data = read_valid("waiting_corridor")
    data["start_areas"]["hall"]["premovement"] = {"distribution": family, "a": a, "b": b}
    assert _rejected(data).path == f"start_areas.hall.premovement.{key}"
    assert not jsonschema.Draft202012Validator(load_schema()).is_valid(data)


@pytest.mark.parametrize("family,a,b", [("lognormal", -2.0, 0.5), ("uniform", 0.0, 0.0)])
def test_premovement_parameters_on_the_boundary_are_accepted(family, a, b):
    data = read_valid("waiting_corridor")
    data["start_areas"]["hall"]["premovement"] = {"distribution": family, "a": a, "b": b}
    validate(data)
    jsonschema.validate(data, load_schema())


def test_schema_and_validator_agree_on_every_fixture():
    schema_validator = jsonschema.Draft202012Validator(load_schema())
    for path in sorted(FORMAT_DIR.glob("*/*.json")):
        data = json.loads(path.read_text())
        schema_ok = schema_validator.is_valid(data)
        try:
            validate(data)
            validator_ok = True
        except ScenarioFormatError:
            validator_ok = False
        if path.stem in CROSS_REFERENCE_ONLY:
            assert schema_ok and not validator_ok, path.stem
        else:
            assert schema_ok == validator_ok, path.stem
