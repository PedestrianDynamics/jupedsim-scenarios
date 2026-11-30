"""The converter from the old scenario format to format v3 (scripts/convert_legacy_scenario.py)."""

from __future__ import annotations

import copy
import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest
from shapely import wkt as shapely_wkt
from shapely.geometry import Polygon

from jupedsim_scenarios.engine_input import to_engine_input
from jupedsim_scenarios.format_v3 import ScenarioFormatError, validate

ROOT = pathlib.Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "golden"
# Old scenarios kept in their old form: the golden fixtures, the waiting
# corridor and a zip export.
LEGACY = ROOT / "tests" / "legacy_inputs"


def _load_script():
    path = ROOT / "scripts" / "convert_legacy_scenario.py"
    spec = importlib.util.spec_from_file_location("convert_legacy_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()
convert = script.convert


OLD_INPUTS = sorted(path.name for path in LEGACY.iterdir())
# Old inputs whose v3 document to_engine_input rejects as needing plan B.
PLAN_B_INPUTS: set[str] = set()


def read_old(name: str) -> tuple[dict, str]:
    """Old dictionary and walkable WKT of a named input under ``tests/legacy_inputs``."""
    for path in LEGACY.iterdir():
        if path.name == name or path.stem == name:
            return script.read_old_file(path)
    raise FileNotFoundError(f"no old input named {name!r} in {LEGACY}")


# --- small old dictionaries ------------------------------------------------

WALKABLE = "POLYGON ((0 0, 20 0, 20 10, 0 10, 0 0))"


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def old_scenario(params=None, *, routed=True):
    """A one-room old scenario: a 4 x 5 m start area and an exit at the right."""
    area = {
        "type": "polygon",
        "coordinates": _rect(1, 1, 5, 6),
        "parameters": {"number": 10, "radius": 0.2, "v0": 1.2, **(params or {})},
    }
    data = {
        "config": {
            "simulation_settings": {
                "simulationParams": {
                    "model_type": "CollisionFreeSpeedModel",
                    "max_simulation_time": 60,
                    "dt": 0.01,
                },
                "baseSeed": 7,
            }
        },
        "exits": {"jps-exits_0": {"type": "polygon", "coordinates": _rect(19, 4, 20, 6)}},
        "distributions": {"jps-distributions_0": area},
        "checkpoints": {},
        "zones": {},
        "journeys_v2": [],
    }
    if routed:
        data["journeys_v2"] = [{"id": "j", "sequence": ["jps-exits_0"]}]
        area["journey_weights"] = [{"journey_id": "j", "weight": 100}]
    return data


def start_area(v3):
    return v3["start_areas"]["jps-distributions_0"]


# --- the brief's named cases -----------------------------------------------


def test_implied_wait_becomes_an_explicit_route():
    v3, notes = convert(*read_old("waiting-stage-corridor"))
    route = next(iter(v3["routes"].values()))
    assert route["targets"] == ["jps-checkpoints_0", "jps-exits_0"]
    assert start_area(v3)["routes"] == [{"route": next(iter(v3["routes"])), "weight": 1}]
    assert not any("approximate" in note for note in notes)


def test_percentage_with_flow_goes_to_arrivals():
    # 20 m2 / (pi 0.2^2) = 159.2; half of it, floored: 79; 50 % of 79: 39.
    old = old_scenario(
        {
            "distribution_mode": "by_percentage",
            "percentage": 50,
            "use_flow_spawning": True,
            "flow_start_time": 0,
            "flow_end_time": 10,
        }
    )
    v3, notes = convert(old, WALKABLE)
    assert start_area(v3)["arrivals"] == [{"start": 0, "end": 10, "number": 39}]
    assert "initial" not in start_area(v3)
    assert any(note.startswith("jps-distributions_0") and "39" in note for note in notes)


def test_percentage_without_flow_goes_to_initial():
    old = old_scenario({"distribution_mode": "by_percentage", "percentage": 50})
    v3, _ = convert(old, WALKABLE)
    assert start_area(v3)["initial"] == {"number": 39}
    assert "arrivals" not in start_area(v3)


def test_multi_window_schedule_is_noted():
    schedule = [
        {"flow_start_time": 0, "flow_end_time": 5, "number": 5},
        {"flow_start_time": 65, "flow_end_time": 70, "number": 5, "strict": True},
    ]
    old = old_scenario({"use_flow_spawning": True, "flow_schedule": schedule, "initial_number": 3})
    v3, notes = convert(old, WALKABLE)
    assert start_area(v3)["arrivals"] == [
        {"start": 0, "end": 5, "number": 5},
        {"start": 65, "end": 70, "number": 5, "strict": True},
    ]
    assert start_area(v3)["initial"] == {"number": 3}
    assert any(
        note.startswith("jps-distributions_0") and "arrival windows" in note for note in notes
    )


def test_single_window_is_not_noted():
    old = old_scenario(
        {
            "use_flow_spawning": True,
            "flow_start_time": 2,
            "flow_end_time": 8,
            "strict_spawning": True,
        }
    )
    v3, notes = convert(old, WALKABLE)
    assert start_area(v3)["arrivals"] == [{"start": 2, "end": 8, "number": 10, "strict": True}]
    assert not any("arrival windows" in note for note in notes)


def _two_exits_with_a_wait():
    old = old_scenario({"number": 10}, routed=False)
    old["distributions"]["jps-distributions_0"]["coordinates"] = _rect(2, 1, 18, 9)
    old["exits"] = {
        "jps-exits_0": {"type": "polygon", "coordinates": _rect(0, 4, 1, 6)},
        "jps-exits_1": {"type": "polygon", "coordinates": _rect(19, 4, 20, 6)},
    }
    old["checkpoints"] = {
        "jps-checkpoints_0": {
            "type": "polygon",
            "coordinates": _rect(9, 0, 11, 10),
            "waiting_time": 2,
        },
    }
    return old


def test_spawn_dependent_exit_choice_is_noted_as_approximate():
    v3, notes = convert(_two_exits_with_a_wait(), WALKABLE)
    targets = sorted(route["targets"] for route in v3["routes"].values())
    assert targets == [["jps-checkpoints_0", "jps-exits_0"], ["jps-checkpoints_0", "jps-exits_1"]]
    weights = [item["weight"] for item in start_area(v3)["routes"]]
    assert len(weights) == 2 and weights[0] == weights[1]
    assert any(note.startswith("jps-distributions_0") and "approximate" in note for note in notes)


@pytest.mark.parametrize("name", OLD_INPUTS)
def test_converted_files_validate(name):
    old, wkt = script.read_old_file(LEGACY / name)
    v3, notes = convert(old, wkt)
    validate(v3)
    json.dumps(v3)
    try:
        to_engine_input(v3)
    except ScenarioFormatError as exc:
        assert "not supported yet" in str(exc), str(exc)
        assert name in PLAN_B_INPUTS, f"{name} is not supported yet: {exc}"
    else:
        assert name not in PLAN_B_INPUTS


# --- what the old file says survives the translation ------------------------


def _engine_profile(v3, area_id="jps-distributions_0"):
    engine, _ = to_engine_input(v3)
    mix = engine["distributions"][area_id]["parameters"]["population_mix"]
    assert [item["share"] for item in mix] == [100]
    return engine["population_profiles"][mix[0]["profile"]]


def test_area_radius_and_speed_reach_the_engine():
    v3, _ = convert(old_scenario({"radius": 0.15, "v0": 1.2}), WALKABLE)
    assert _engine_profile(v3) == {
        "radius": {"distribution": "constant", "mean": 0.15},
        "desired_speed": {"distribution": "constant", "mean": 1.2},
    }


def test_gaussian_radius_reaches_the_engine():
    old = old_scenario({"radius_distribution": "gaussian", "radius_std": 0.05})
    v3, _ = convert(old, WALKABLE)
    assert _engine_profile(v3)["radius"] == {"distribution": "gaussian", "mean": 0.2, "std": 0.05}


def test_identical_areas_share_one_profile():
    old = old_scenario()
    second = copy.deepcopy(old["distributions"]["jps-distributions_0"])
    second["coordinates"] = _rect(6, 1, 10, 6)
    old["distributions"]["jps-distributions_1"] = second
    v3, _ = convert(old, WALKABLE)
    assert len(v3["start_areas"]) == 2
    assert len(v3["agent_profiles"]) == 1


WALKABLE_WITH_HOLE = "POLYGON ((0 0, 20 0, 20 10, 0 10, 0 0), (8 4, 12 4, 12 7, 8 7, 8 4))"


def test_walkable_area_round_trips_exactly():
    old, wkt = read_old("journeys")
    walkables = [(old, wkt), (old_scenario(), WALKABLE_WITH_HOLE)]
    for old, wkt in walkables:
        _, translated = to_engine_input(convert(old, wkt)[0])
        assert shapely_wkt.loads(translated).equals_exact(shapely_wkt.loads(wkt), 0)


def test_values_left_to_the_loader_are_written_and_noted():
    v3, notes = convert(*read_old("waiting-stage-corridor"))
    assert v3["simulation"] == {"seed": 42, "dt": 0.01, "max_time": 60}
    assert v3["model"]["type"] == "CollisionFreeSpeedModelTordeux2016"
    assert [note for note in notes if note.startswith("simulation:")] == [
        "simulation: dt was left to the loader; written as dt=0.01"
    ]


def test_top_level_seed_wins_over_base_seed():
    old = old_scenario()
    old["seed"] = 3
    v3, _ = convert(old, WALKABLE)
    assert v3["simulation"]["seed"] == 3


def test_model_names_and_prefixed_parameters():
    old = old_scenario()
    old["config"]["simulation_settings"]["simulationParams"].update(
        model_type="GeneralizedCentrifugalForceModel",
        gcfm_strength_neighbor_repulsion=0.4,
        mass=70,
        sfm_friction=1,
    )
    v3, _ = convert(old, WALKABLE)
    assert v3["model"] == {
        "type": "GeneralizedCentrifugalForceModel",
        "parameters": {"strength_neighbor_repulsion": 0.4},
        "agent_defaults": {"mass": 70},
    }


def test_anticipation_aliases_become_jupedsim_names():
    old = old_scenario()
    old["config"]["simulation_settings"]["simulationParams"].update(
        model_type="AnticipationVelocityModel", T=1.5, s0=0.4
    )
    v3, _ = convert(old, WALKABLE)
    assert v3["model"]["type"] == "AnticipationVelocityModel"
    assert v3["model"]["agent_defaults"] == {"anticipation_time": 1.5, "reaction_time": 0.4}


def test_slowing_waypoint_becomes_a_zone_and_a_plain_waypoint():
    old = old_scenario()
    old["checkpoints"] = {
        "jps-checkpoints_0": {
            "type": "polygon",
            "coordinates": _rect(9, 0, 11, 10),
            "speed_factor": 0.5,
        }
    }
    old["zones"] = {"jps-zones_0": {"coordinates": _rect(14, 0, 15, 10), "speed_factor": 0.8}}
    v3, notes = convert(old, WALKABLE)
    assert v3["waypoints"]["jps-checkpoints_0"] == {
        "areas": [{"region": "floor", "boundary": _rect(9, 0, 11, 10)[:-1]}]
    }
    assert v3["zones"]["jps-zones_1"] == {
        "region": "floor",
        "boundary": _rect(9, 0, 11, 10)[:-1],
        "speed_factor": 0.5,
    }
    assert any(note.startswith("jps-checkpoints_0") and "jps-zones_1" in note for note in notes)


def test_gaussian_wait_keeps_the_engine_default_std():
    old = copy.deepcopy(_two_exits_with_a_wait())
    old["checkpoints"]["jps-checkpoints_0"]["waiting_time_distribution"] = "gaussian"
    v3, _ = convert(old, WALKABLE)
    assert v3["waypoints"]["jps-checkpoints_0"]["waiting_time"] == {
        "distribution": "gaussian",
        "mean": 2,
        "std": 1.0,
    }


def test_circle_keeps_its_polygon_and_moves_centre_to_editor():
    old = old_scenario()
    old["checkpoints"] = {
        "jps-checkpoints_0": {
            "type": "polygon",
            "coordinates": _rect(9, 4, 11, 6),
            "shape": "circle",
            "center": [10, 5],
            "radius": 1.0,
        }
    }
    v3, _ = convert(old, WALKABLE)
    assert v3["waypoints"]["jps-checkpoints_0"]["areas"][0]["boundary"] == _rect(9, 4, 11, 6)[:-1]
    assert v3["editor"]["circles"]["jps-checkpoints_0"] == {"center": [10, 5], "radius": 1.0}


def test_premovement_without_parameters_takes_the_preset():
    old = old_scenario(
        {
            "use_premovement": True,
            "premovement_distribution": "uniform",
            "premovement_param_a": None,
            "premovement_param_b": None,
        }
    )
    v3, notes = convert(old, WALKABLE)
    assert start_area(v3)["premovement"] == {"distribution": "uniform", "a": 0.0, "b": 60.0}
    assert any(note.startswith("jps-distributions_0") and "pre-movement" in note for note in notes)


def test_fallback_file_without_waits_keeps_no_routes():
    v3, _ = convert(old_scenario(routed=False), WALKABLE)
    assert "routes" not in v3
    assert "routes" not in start_area(v3)


def test_area_overrides_go_to_the_profile_and_are_not_supported_yet():
    old = old_scenario(
        {"agent_parameter_overrides": {"CollisionFreeSpeedModel": {"time_gap": 2.0}}}
    )
    v3, notes = convert(old, WALKABLE)
    profile = v3["agent_profiles"][start_area(v3)["profiles"][0]["profile"]]
    assert profile["time_gap"] == {"distribution": "constant", "mean": 2.0}
    assert any("not supported yet" in note for note in notes)
    with pytest.raises(ScenarioFormatError, match="per-profile model fields are not supported yet"):
        to_engine_input(v3)


def test_non_canonical_ids_are_noted():
    old = old_scenario()
    old["distributions"] = {"start": old["distributions"]["jps-distributions_0"]}
    v3, notes = convert(old, WALKABLE)
    assert "start" in v3["start_areas"]
    assert any(note.startswith("start:") and "jps-distributions_0" in note for note in notes)


def test_sorting_out_of_file_order_is_noted():
    old = old_scenario()
    area = old["distributions"]["jps-distributions_0"]
    old["distributions"] = {"jps-distributions_1": copy.deepcopy(area), "jps-distributions_0": area}
    v3, notes = convert(old, WALKABLE)
    assert list(v3["start_areas"]) == ["jps-distributions_0", "jps-distributions_1"]
    assert any(note.startswith("start_areas:") and "id order" in note for note in notes)


def test_implied_route_with_sampled_draws_is_noted_as_a_different_run():
    old = _two_exits_with_a_wait()
    old["exits"].pop("jps-exits_0")
    second = copy.deepcopy(old["distributions"]["jps-distributions_0"])
    second["parameters"].update(radius_distribution="gaussian", radius_std=0.03)
    old["distributions"]["jps-distributions_1"] = second
    _, notes = convert(old, WALKABLE)
    assert any(note.startswith("routes:") and "differ from the old run" in note for note in notes)


def test_implied_route_with_a_mix_of_constant_profiles_is_noted_as_a_different_run():
    old, wkt = read_old("waiting-stage-corridor")
    old["population_profiles"] = {
        "small": {
            "radius": {"distribution": "constant", "mean": 0.15},
            "desired_speed": {"distribution": "constant", "mean": 1.2},
        },
        "large": {
            "radius": {"distribution": "constant", "mean": 0.2},
            "desired_speed": {"distribution": "constant", "mean": 1.2},
        },
    }
    mix = [{"profile": "small", "share": 50}, {"profile": "large", "share": 50}]
    old["distributions"]["jps-distributions_0"]["parameters"]["population_mix"] = mix
    _, notes = convert(old, wkt)
    assert any(note.startswith("routes:") and "differ from the old run" in note for note in notes)


def test_old_gaussian_profile_without_std_becomes_constant():
    old, wkt = read_old("waiting-stage-corridor")
    old["population_profiles"] = {
        "adult": {
            "radius": {"distribution": "gaussian", "mean": 0.2, "min": 0.1, "max": 0.3},
            "desired_speed": {"distribution": "constant", "mean": 1.2},
        },
    }
    mix = [{"profile": "adult", "share": 100}]
    old["distributions"]["jps-distributions_0"]["parameters"]["population_mix"] = mix
    v3, _ = convert(old, wkt)
    validate(v3)
    (profile,) = v3["agent_profiles"].values()
    assert profile["radius"] == {"distribution": "constant", "mean": 0.2}


def test_implied_route_with_one_constant_area_keeps_the_run():
    _, notes = convert(*read_old("waiting-stage-corridor"))
    assert not any("differ from the old run" in note for note in notes)


def test_dropped_obstacles_and_transitions_are_noted():
    old = old_scenario()
    old["obstacles"] = {"jps-obstacles_0": {"height": 3}}
    old["transitions"] = [{"from": "jps-distributions_0", "to": "jps-exits_0"}]
    _, notes = convert(old, WALKABLE)
    assert any(note.startswith("obstacles:") for note in notes)
    assert any(note.startswith("transitions:") for note in notes)


def test_directory_with_two_json_files_is_rejected(tmp_path):
    for name in ("a.json", "b.json"):
        (tmp_path / name).write_text("{}")
    (tmp_path / "geometry.wkt").write_text(WALKABLE)
    with pytest.raises(ValueError, match=r"expected exactly one \.json file, found 2"):
        script.read_old_file(tmp_path)


def test_unknown_model_type_is_rejected():
    old = old_scenario()
    old["config"]["simulation_settings"]["simulationParams"]["model_type"] = "TeleportModel"
    with pytest.raises(ValueError, match="unknown model type 'TeleportModel'"):
        convert(old, WALKABLE)


def test_command_line_writes_the_file_and_prints_notes(tmp_path, capsys):
    out = tmp_path / "scenario.json"
    script.main([str(LEGACY / "waiting-stage-corridor"), str(out)])
    validate(json.loads(out.read_text()))
    assert "simulation: dt was left to the loader" in capsys.readouterr().out


# --- golden runs -----------------------------------------------------------

_RUN = """
import json, sys
from jupedsim_scenarios import load_scenario, run_scenario

document, out = sys.argv[1:3]
result = run_scenario(load_scenario(document), every_nth_frame=10, output_path=out)
if not result.success:
    sys.exit(f"simulation failed: {result.metrics.get('message', 'unknown')}")
print(json.dumps({"evacuation_time": result.evacuation_time, "agents": result.total_agents}))
"""

EXPECTED = json.loads((GOLDEN / "expected.json").read_text())
sys.path.insert(0, str(GOLDEN))
from hash_trajectory import hash_trajectory  # noqa: E402

# Golden fixtures written in format v3 have no old source to convert; every
# other entry must have one under tests/legacy_inputs/.
WRITTEN_IN_V3 = {"two_windows_initial", "staircase", "exit_by_travel_time"}
CONVERTED_GOLDEN = sorted(set(EXPECTED) - WRITTEN_IN_V3)


@pytest.mark.parametrize("name", CONVERTED_GOLDEN)
def test_converted_golden_fixture_reproduces_its_run(name, tmp_path):
    """Each run is a fresh process, as in test_golden_run.

    The run takes seed and dt from the converted document, so a wrong value
    from the converter fails here.
    """
    pytest.importorskip("jupedsim")
    expected = EXPECTED[name]
    old, wkt = script.read_old_file(LEGACY / name)
    v3, _ = convert(old, wkt)
    assert v3["simulation"]["seed"] == expected["seed"]
    assert v3["simulation"]["dt"] == expected["dt"]
    document = tmp_path / "scenario.json"
    document.write_text(json.dumps(v3))
    out = tmp_path / f"{name}.h5"
    cmd = [sys.executable, "-c", _RUN, str(document), str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout.strip().splitlines()[-1])
    assert summary["agents"] == sum(
        d["parameters"]["number"] for d in old["distributions"].values()
    )
    assert hash_trajectory(out) == expected["hash"]
    assert summary["evacuation_time"] == pytest.approx(expected["time_to_all_arrived"], abs=1e-6)


def test_region_polygon_is_kept_without_its_closing_point():
    v3, _ = convert(old_scenario(), WALKABLE)
    region = v3["geometry"]["regions"][0]
    assert region["boundary"] == [[0.0, 0.0], [20.0, 0.0], [20.0, 10.0], [0.0, 10.0]]
    assert Polygon(region["boundary"]).equals(shapely_wkt.loads(WALKABLE))
