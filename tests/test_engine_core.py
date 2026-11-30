"""The engine on native JuPedSim targets and routes."""

import copy
import json
from pathlib import Path

import jupedsim as jps
import pytest
from format_helpers import bare_document, read_valid
from shapely.geometry import Point, Polygon

from jupedsim_scenarios import Scenario, ScenarioFormatError, run_scenario
from jupedsim_scenarios import engine as engine_module

COLUMNS = ["frame", "id", "x", "y", "z", "region"]


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _run(data, **kwargs):
    kwargs.setdefault("every_nth_frame", 1)
    result = run_scenario(Scenario(data), **kwargs)
    return result, result.trajectory_dataframe()


def _staircase(**start_areas):
    """The staircase geometry and its exit, with plain start areas."""
    data = read_valid("staircase")
    for key in ("waypoints", "zones", "routes"):
        del data[key]
    data["start_areas"] = start_areas
    return data


def _office(number=10):
    return {"region": "upper", "boundary": _rect(1, 14, 6, 19), "initial": {"number": number}}


def _mark_entries(frames, shapes, row):
    for i, shape in enumerate(shapes):
        if frames[i] is None and shape.contains(Point(row.x, row.y)):
            frames[i] = row.frame


def _first_frames(table, areas):
    """Per agent, the first frame inside each (buffered) area, in the given order."""
    shapes = [Polygon(boundary).buffer(0.15) for boundary in areas]
    first = {}
    for row in table.itertuples():
        _mark_entries(first.setdefault(row.id, [None] * len(shapes)), shapes, row)
    return first


def test_staircase_agents_cross_every_region_downwards():
    data = read_valid("staircase")
    for key in ("waypoints", "zones", "routes"):
        del data[key]
    for key in ("arrivals", "premovement", "routes"):
        del data["start_areas"]["office"][key]

    result, table = _run(data)

    assert list(table.columns) == COLUMNS
    assert result.success and result.agents_evacuated == 50
    assert table["z"].between(0.0, 3.0).all()
    for _, rows in table.sort_values("frame").groupby("id"):
        # In a crowd an agent may step back across a connector edge; the
        # order of first entry is what counts.
        first_entries = list(dict.fromkeys(rows["region"]))
        assert first_entries == ["upper", "stair_upper", "landing", "stair_lower", "ground"]
        assert rows["z"].iloc[0] == pytest.approx(3.0)
        assert rows["z"].iloc[-1] == pytest.approx(0.0)


WALLED_FLOOR = (
    Path(__file__).parent / "golden" / "fixtures" / "exit_by_travel_time" / "scenario.json"
)


def _walled_floor():
    """Exit ``behind`` is nearest in a straight line but walled off; ``open`` is not.

    A 50 m x 40 m floor with a wall at x = 4..5 in front of ``behind``; the
    start area of 8 agents lies off-centre, away from the line y = 20
    through both exits. The golden run records it too.
    """
    return json.loads(WALLED_FLOOR.read_text())


def test_agents_without_a_route_take_the_exit_with_the_lower_travel_time():
    data = _walled_floor()
    for x, y in _rect(18, 23, 22, 27):
        # Every corner of the start area is nearer to "behind" in a straight line.
        assert Point(x, y).distance(Point(1, 20)) < Point(x, y).distance(Point(49, 20))

    result, table = _run(data)

    assert result.success and result.agents_evacuated == 8
    last = table.sort_values("frame").groupby("id").tail(1)
    assert (last["x"] > 45).all()


def test_route_targets_are_visited_in_order():
    data = bare_document(30, 10, max_time=120)
    w1, w2 = _rect(20, 0, 22, 10), _rect(5, 0, 7, 10)
    data["waypoints"] = {
        "w1": {"areas": [{"region": "floor", "boundary": w1}]},
        "w2": {"areas": [{"region": "floor", "boundary": w2}]},
    }
    data["exits"] = {"main": {"areas": [{"region": "floor", "boundary": _rect(29, 4, 30, 6)}]}}
    data["routes"] = {"tour": {"targets": ["w1", "w2", "main"]}}
    # w2 lies nearer the start area than w1.
    data["start_areas"] = {
        "hall": {
            "region": "floor",
            "boundary": _rect(9, 2, 13, 7),
            "initial": {"number": 6},
            "routes": [{"route": "tour", "weight": 1.0}],
        }
    }

    result, table = _run(data)

    assert result.success
    first = _first_frames(table, [w1, w2, _rect(29, 4, 30, 6)])
    assert len(first) == 6
    for frames in first.values():
        assert None not in frames
        assert frames[0] < frames[1] < frames[2]


def _two_routes():
    data = _walled_floor()
    data["waypoints"] = {
        "north": {"areas": [{"region": "floor", "boundary": _rect(30, 34, 32, 38)}]}
    }
    data["routes"] = {
        "direct": {"targets": ["open"]},
        "via_north": {"targets": ["north", "open"]},
    }
    data["agent_profiles"] = {
        "walker": {
            "radius": {"distribution": "constant", "mean": 0.2},
            "desired_speed": {"distribution": "gaussian", "mean": 1.3, "std": 0.2},
        }
    }
    area = data["start_areas"]["crowd"]
    area["profiles"] = [{"profile": "walker", "share": 1.0}]
    area["routes"] = [{"route": "direct", "weight": 1.0}, {"route": "via_north", "weight": 1.0}]
    return data


def test_same_document_gives_the_same_table_in_one_process():
    data = _two_routes()

    _, first = _run(copy.deepcopy(data))
    _, second = _run(copy.deepcopy(data))
    _run(_staircase(office=_office(5)))
    _, third = _run(copy.deepcopy(data))

    assert sorted(first["id"].unique()) == list(range(1, 9))
    assert first.equals(second)
    assert first.equals(third)
    north = data["waypoints"]["north"]["areas"][0]["boundary"]
    via_north = [frames[0] is not None for frames in _first_frames(first, [north]).values()]
    assert any(via_north) and not all(via_north)


def test_exit_area_on_each_floor_takes_agents_of_that_floor():
    data = _staircase(
        office=_office(5),
        lobby={"region": "ground", "boundary": _rect(1, 14, 6, 19), "initial": {"number": 5}},
    )
    street = _rect(0, 9, 1, 11)
    data["exits"]["street"]["areas"].append({"region": "upper", "boundary": street})

    result, table = _run(data)

    assert result.success and result.agents_evacuated == 10
    ordered = table.sort_values("frame").groupby("id")
    first = ordered.head(1).set_index("id").sort_index()
    last = ordered.tail(1).set_index("id").sort_index()
    assert (first["region"] == last["region"]).all()
    assert set(first["region"]) == {"upper", "ground"}
    exit_area = Polygon(street).buffer(0.5)
    assert all(exit_area.contains(Point(x, y)) for x, y in zip(last["x"], last["y"], strict=True))


def test_a_geometry_with_unreachable_cells_names_the_geometry():
    # Two rooms joined by a gap narrower than a floor-field cell.
    gap = 0.1
    data = bare_document()
    data["geometry"]["regions"][0]["boundary"] = [
        [0, 0], [5, 0], [5, 2], [5.5, 2], [5.5, 0], [10, 0], [10, 5],
        [5.5, 5], [5.5, 2 + gap], [5, 2 + gap], [5, 5], [0, 5],
    ]  # fmt: skip
    data["exits"] = {"door": {"areas": [{"region": "floor", "boundary": _rect(9, 2, 10, 3)}]}}
    data["start_areas"] = {
        "a": {"region": "floor", "boundary": _rect(1, 1, 3, 4), "initial": {"number": 2}}
    }

    with pytest.raises(ScenarioFormatError, match="could not be reached") as caught:
        run_scenario(Scenario(data))
    assert caught.value.path == "geometry"


def test_a_set_up_error_of_jupedsim_keeps_its_own_message(monkeypatch):
    def refuse(**kwargs):
        raise jps.SimulationError("the time step is too large")

    monkeypatch.setattr(engine_module.jps, "Simulation", refuse)
    with pytest.raises(ScenarioFormatError) as caught:
        run_scenario(Scenario(read_valid("waiting_corridor")))

    assert str(caught.value) == (
        "geometry: JuPedSim could not set up the simulation: the time step is too large"
    )


def test_reaching_max_time_with_agents_left_is_a_timeout():
    data = _walled_floor()
    data["simulation"]["max_time"] = 2

    result, _ = _run(data)

    assert result.metrics["status"] == "timeout"
    assert not result.success
    assert result.total_agents == 8
    assert result.agents_evacuated + result.agents_remaining == result.total_agents
    assert result.agents_remaining > 0
    assert result.arrivals_not_created == 0


def test_one_region_table_has_z_region_and_run_local_ids():
    data = bare_document(10, 10)
    data["exits"] = {"door": {"areas": [{"region": "floor", "boundary": _rect(9, 4, 10, 6)}]}}
    data["start_areas"] = {
        "a": {"region": "floor", "boundary": _rect(1, 1, 4, 8), "initial": {"number": 3}}
    }

    table = run_scenario(Scenario(data)).trajectory_dataframe()

    assert list(table.columns) == ["frame", "id", "x", "y", "z", "region"]
    assert set(table["region"]) == {"floor"}
    assert sorted(table["id"].unique()) == [1, 2, 3]


def _corridor_without_routes(start_areas, exits):
    data = bare_document(20, 5, max_time=120)
    data["exits"] = {
        name: {"areas": [{"region": "floor", "boundary": boundary}]}
        for name, boundary in exits.items()
    }
    data["start_areas"] = {
        name: {"region": "floor", "boundary": boundary, "initial": {"number": 6}}
        for name, boundary in start_areas.items()
    }
    return data


def _holding_waypoints(desk, gate):
    """A waypoint that makes agents wait and one that limits their throughput."""
    return {
        "desk": {
            "areas": [{"region": "floor", "boundary": desk}],
            "waiting_time": {"distribution": "constant", "mean": 3.0},
        },
        "gate": {"areas": [{"region": "floor", "boundary": gate}], "max_throughput": 0.5},
    }


def test_a_waypoint_no_route_names_does_not_change_the_run():
    data = _corridor_without_routes({"hall": _rect(1, 1, 5, 4)}, {"main": _rect(19, 1, 20, 4)})
    plain, plain_table = _run(data, seed=4)
    data["waypoints"] = _holding_waypoints(_rect(9, 0, 11, 5), _rect(14, 0, 15, 5))
    with_desk, desk_table = _run(data, seed=4)

    assert plain.success and with_desk.success
    assert with_desk.evacuation_time == plain.evacuation_time
    assert desk_table.equals(plain_table)


def test_agents_without_a_route_use_the_exit_on_their_side_past_a_waypoint():
    data = _corridor_without_routes(
        {"west_hall": _rect(3, 1, 6, 4), "east_hall": _rect(14, 1, 17, 4)},
        {"west": _rect(0, 0, 2, 5), "east": _rect(18, 0, 20, 5)},
    )
    data["waypoints"] = _holding_waypoints(_rect(9, 2, 11, 3), _rect(7, 0, 8, 5))

    result, table = _run(data, seed=4)

    assert result.success and result.agents_evacuated == 12
    first = table.sort_values("frame").groupby("id").head(1).set_index("id")
    last = table.sort_values("frame").groupby("id").tail(1).set_index("id")
    west = first.index[first["x"] < 10]
    east = first.index[first["x"] > 10]
    assert len(west) == len(east) == 6
    assert (last.loc[west, "x"] < 3).all()
    assert (last.loc[east, "x"] > 17).all()
