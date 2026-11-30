"""Numpy numbers are accepted where the format expects a number, and stored as
plain Python numbers, so a scenario set from a sweep axis saves as JSON."""

import copy
import json

import numpy as np
import pytest
from format_helpers import read_valid

from jupedsim_scenarios import (
    Scenario,
    ScenarioFormatError,
    load_scenario,
    run_local,
    run_scenario,
    save_scenario,
)
from jupedsim_scenarios.format_v3 import validate


def _scenario():
    return Scenario(raw=read_valid("waiting_corridor"))


def _plain(value):
    """True if ``value`` and everything in it are plain Python values."""
    if isinstance(value, dict):
        return all(_plain(v) for v in value.values())
    if isinstance(value, list):
        return all(_plain(v) for v in value)
    return type(value) in (int, float, str, bool, type(None))


def test_set_initial_count_takes_a_numpy_integer():
    scenario = _scenario()
    scenario.set_initial_count("hall", np.int64(7))

    number = scenario.start_areas["hall"]["initial"]["number"]
    assert number == 7 and type(number) is int


def test_set_arrivals_takes_numpy_numbers():
    scenario = _scenario()
    window = {"start": np.float32(0.0), "end": np.float64(4.0), "number": np.int64(3)}
    scenario.set_arrivals("hall", [window])

    assert scenario.start_areas["hall"]["arrivals"] == [{"start": 0.0, "end": 4.0, "number": 3}]
    assert _plain(scenario.raw)


@pytest.mark.parametrize("value", [True, np.bool_(True), 7.0, np.float64(7.0)])
def test_set_initial_count_refuses_what_is_not_an_integer(value):
    with pytest.raises(ValueError, match="count must be a positive integer"):
        _scenario().set_initial_count("hall", value)


def test_a_raw_document_with_numpy_numbers_validates():
    data = read_valid("waiting_corridor")
    data["simulation"]["seed"] = np.int64(3)
    data["simulation"]["max_time"] = np.float32(30)
    data["start_areas"]["hall"]["initial"]["number"] = np.int32(4)

    validate(data)


@pytest.mark.parametrize("value", [True, np.bool_(True)])
def test_a_boolean_is_not_a_number_of_the_document(value):
    data = read_valid("waiting_corridor")
    data["simulation"]["max_time"] = value

    with pytest.raises(ScenarioFormatError, match="must be a number"):
        validate(data)


@pytest.mark.parametrize("value", [True, np.bool_(True), np.float64(3.0)])
def test_a_boolean_or_float_is_not_an_integer_of_the_document(value):
    data = read_valid("waiting_corridor")
    data["start_areas"]["hall"]["initial"]["number"] = value

    with pytest.raises(ScenarioFormatError, match="must be an integer"):
        validate(data)


def test_a_scenario_set_with_numpy_numbers_saves_and_loads(tmp_path):
    scenario = _scenario()
    scenario.seed = np.int64(5)
    scenario.max_simulation_time = np.float32(40)
    scenario.set_initial_count("hall", np.int64(6))
    scenario.add_start_area(
        [(1, 1), (2, 1), (2, 2), (1, 2)], number=np.int64(2), radius=np.float32(0.25)
    )
    scenario.set_agent_params("hall", desired_speed=np.float32(1.25))
    scenario.add_exit([(0, 0), (0.5, 0), (0.5, 0.5), (0, 0.5)], max_throughput=np.float32(1.5))
    scenario.add_zone([(3, 1), (4, 1), (4, 2), (3, 2)], speed_factor=np.float32(0.5))
    scenario.add_waypoint([(5, 1), (6, 1), (6, 2), (5, 2)], waiting_time=np.int64(2))
    before = copy.deepcopy(scenario.raw)

    save_scenario(scenario, tmp_path / "scenario.json")
    loaded = load_scenario(tmp_path / "scenario.json")

    assert _plain(scenario.raw)
    assert loaded.raw == json.loads(json.dumps(before))
    assert loaded.raw["start_areas"]["hall"]["initial"]["number"] == 6


def _numpy_document():
    data = read_valid("waiting_corridor")
    data["simulation"]["seed"] = np.int64(3)
    data["start_areas"]["hall"]["initial"]["number"] = np.int64(4)
    area = data["start_areas"]["hall"]
    area["boundary"] = [[np.float64(x), np.float64(y)] for x, y in area["boundary"]]
    return data


def test_a_raw_document_with_numpy_numbers_runs_saves_and_reloads(tmp_path):
    data = _numpy_document()
    plain = json.loads(json.dumps(data, default=lambda v: v.item()))
    validate(data)
    scenario = Scenario(raw=data)

    assert _plain(scenario.raw)
    result = run_scenario(scenario)
    result.cleanup()
    save_scenario(scenario, tmp_path / "scenario.json")
    assert load_scenario(tmp_path / "scenario.json").raw == plain
    sweep = run_local(scenario, out_dir=tmp_path / "local", seeds=2, workers=1)
    assert json.loads((tmp_path / "local" / "scenario.json").read_text()) == plain
    sweep.cleanup()


def test_numpy_numbers_put_into_raw_later_still_save(tmp_path):
    scenario = _scenario()
    scenario.raw["simulation"]["seed"] = np.int64(9)

    save_scenario(scenario, tmp_path / "scenario.json")
    assert load_scenario(tmp_path / "scenario.json").seed == 9
