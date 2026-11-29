"""``Scenario.to_json`` / ``save_scenario`` round-trip.

``save_scenario`` mirrors ``load_scenario``: it writes ``scenario.json``
as a file, into a directory or into a ZIP, and ``load_scenario`` reads
each of them back unchanged.
"""

from __future__ import annotations

import json
import zipfile

import pytest
from format_helpers import bare_document

from jupedsim_scenarios import Scenario, ScenarioFormatError, load_scenario, save_scenario


def _scenario() -> Scenario:
    s = Scenario(raw=bare_document())
    s.add_start_area([(0, 0), (2, 0), (2, 2), (0, 2)], number=15)
    s.add_exit([(8, 0), (10, 0), (10, 10), (8, 10)])
    return s


def test_to_json_is_the_document():
    s = _scenario()
    data = json.loads(s.to_json())
    assert data == s.raw
    assert list(data) == list(s.raw)


def test_save_scenario_writes_file_and_creates_parent_dir(tmp_path):
    s = _scenario()
    target = tmp_path / "nested" / "scenario.json"
    save_scenario(s, target)
    assert json.loads(target.read_text()) == s.raw


def test_save_scenario_into_a_directory(tmp_path):
    s = _scenario()
    save_scenario(s, tmp_path / "out")
    assert json.loads((tmp_path / "out" / "scenario.json").read_text()) == s.raw
    assert load_scenario(tmp_path / "out").raw == s.raw


def test_save_scenario_into_a_zip(tmp_path):
    s = _scenario()
    target = tmp_path / "export.zip"
    save_scenario(s, target)
    with zipfile.ZipFile(target) as zf:
        assert zf.namelist() == ["scenario.json"]
    assert load_scenario(target).raw == s.raw


def test_save_scenario_validates_before_writing(tmp_path):
    s = _scenario()
    s.raw["start_areas"] = {}
    target = tmp_path / "scenario.json"
    with pytest.raises(ScenarioFormatError):
        save_scenario(s, target)
    assert not target.exists()


def test_save_keeps_key_order(tmp_path):
    s = _scenario()
    s.raw["editor"] = {"z": 1, "a": 2}
    target = tmp_path / "scenario.json"
    save_scenario(s, target)
    loaded = json.loads(target.read_text())
    assert list(loaded) == list(s.raw)
    assert list(loaded["editor"]) == ["z", "a"]


def test_roundtrip_preserves_scalar_fields(tmp_path):
    s = _scenario()
    s.seed = 1234
    s.max_simulation_time = 120
    s.set_model_params(time_gap=1.5)
    target = tmp_path / "s.json"
    save_scenario(s, target)
    loaded = load_scenario(str(target))
    assert loaded.seed == 1234
    assert loaded.max_simulation_time == 120
    assert loaded.model_type == "CollisionFreeSpeedModel"
    assert loaded.sim_params["time_gap"] == 1.5


def test_roundtrip_preserves_additive_ops(tmp_path):
    s = Scenario(raw=bare_document())
    did = s.add_start_area([(0, 0), (2, 0), (2, 2), (0, 2)], number=20, desired_speed=1.4)
    eid = s.add_exit([(8, 0), (10, 0), (10, 10), (8, 10)], max_throughput=1.5)
    zid = s.add_zone([(4, 4), (6, 4), (6, 6), (4, 6)], speed_factor=0.5)
    sid = s.add_waypoint([(5, 5), (6, 5), (6, 6), (5, 6)], waiting_time=3.0)

    target = tmp_path / "s.json"
    save_scenario(s, target)
    loaded = load_scenario(str(target))

    assert loaded.start_areas[did]["initial"] == {"number": 20}
    profile = loaded.raw["agent_profiles"][loaded.start_areas[did]["profiles"][0]["profile"]]
    assert profile["desired_speed"]["mean"] == 1.4
    assert loaded.exits[eid]["max_throughput"] == 1.5
    assert loaded.zones[zid]["speed_factor"] == 0.5
    assert loaded.waypoints[sid]["waiting_time"] == {"distribution": "constant", "mean": 3.0}


def test_roundtrip_via_to_json_string(tmp_path):
    s = _scenario()
    target = tmp_path / "from_string.json"
    target.write_text(s.to_json(), encoding="utf-8")
    loaded = load_scenario(str(target))
    assert loaded.start_areas[next(iter(loaded.start_areas))]["initial"]["number"] == 15


def test_to_json_raises_on_non_serializable_raw_value():
    # to_json must not stringify unsupported types; the mistake surfaces
    # at save time instead of a round trip that lies about what survived.
    class _NotJsonable:
        pass

    s = _scenario()
    s.raw["editor"] = {"bad": _NotJsonable()}
    with pytest.raises(TypeError):
        s.to_json()


def test_loaded_scenario_runs_after_roundtrip(corridor_scenario, tmp_path):
    pytest.importorskip("jupedsim")
    from jupedsim_scenarios import run_scenario

    target = tmp_path / "corridor.json"
    save_scenario(corridor_scenario, target)
    reloaded = load_scenario(str(target))

    result = run_scenario(reloaded, seed=42)
    try:
        assert result.success
        assert result.agents_evacuated > 0
    finally:
        result.cleanup()
