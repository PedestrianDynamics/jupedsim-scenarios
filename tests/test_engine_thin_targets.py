"""Thin exit and waypoint areas are reached on the native engine.

JuPedSim marks the floor-field cells whose centre lies in a target area
and counts an agent as arrived when it stands in one of them. An agent
cannot come closer to a wall than about its radius and a model-dependent
gap, so a strip at a wall thinner than that holds no cell an agent can
stand in. Whether a given strip holds one depends on where the wall lies
on the floor-field lattice, so the rooms below are 20.1 m wide, and also
20.0 m for a single agent.
"""

import copy
import json
import pathlib

import pytest
from format_helpers import bare_document
from shapely.geometry import Polygon

from jupedsim_scenarios.engine import Engine
from jupedsim_scenarios.geometry import target_area_boundaries

WIDTH = 20.1
MODELS = ("CollisionFreeSpeedModel", "SocialForceModel", "AnticipationVelocityModel")
DEPTHS = (0.05, 0.1, 0.2, 0.25)
FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _area(boundary):
    return {"areas": [{"region": "floor", "boundary": boundary}]}


def _room(model, depth, number, max_time=120, width=WIDTH):
    data = bare_document(width, 10, max_time=max_time)
    data["model"] = {"type": model, "agent_defaults": {"radius": 0.2}}
    data["exits"] = {"main": _area(_rect(width - depth, 4, width, 6))}
    data["start_areas"] = {
        "hall": {"region": "floor", "boundary": _rect(1, 1, 8, 9), "initial": {"number": number}}
    }
    return data


def _run(data):
    engine = Engine(data, seed=None, dt=None, writer=None)
    while not engine.finished:
        engine.step()
    return engine


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("depth", DEPTHS)
def test_forty_agents_leave_through_a_thin_exit_at_a_wall(model, depth):
    engine = _run(_room(model, depth, 40))

    counts = engine.counts()
    assert counts["evacuated"] == 40, counts


@pytest.mark.parametrize("width", (20.0, WIDTH))
@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("depth", DEPTHS)
def test_one_agent_alone_leaves_through_a_thin_exit_at_a_wall(model, depth, width):
    engine = _run(_room(model, depth, 1, max_time=60, width=width))

    assert engine.counts()["evacuated"] == 1
    assert engine.time < 30


def _waiting(engine):
    return {engine.agent_ids[agent_id] for agent_id in engine._holds._release_at}


def test_agents_wait_at_a_thin_waypoint_and_go_on():
    data = _room("CollisionFreeSpeedModel", 1.0, 5)
    data["waypoints"] = {
        "desk": {
            **_area(_rect(14, 0, 14.1, 10)),
            "waiting_time": {"distribution": "constant", "mean": 3.0},
        }
    }
    data["routes"] = {"r": {"targets": ["desk", "main"]}}
    data["start_areas"]["hall"]["routes"] = [{"route": "r", "weight": 1.0}]
    engine = Engine(data, seed=None, dt=None, writer=None)
    waited = set()
    while not engine.finished:
        engine.step()
        waited |= _waiting(engine)
        for agent in engine._agents.values():
            if agent.index > 0:
                assert agent.local_id in waited  # went on only after its wait
    assert waited == {1, 2, 3, 4, 5}
    assert engine.counts()["evacuated"] == 5


def test_agents_leave_through_a_thin_limited_exit_one_per_interval():
    data = _room("CollisionFreeSpeedModel", 0.1, 6)
    data["exits"]["main"]["max_throughput"] = 1.0
    engine = Engine(data, seed=None, dt=None, writer=None)
    removed = []
    while not engine.finished:
        engine.step()
        removed += [engine.time for _ in engine.simulation.removed_agents()]
    assert len(removed) == 6
    assert set(engine.exits_taken.values()) == {"main"}
    gaps = [b - a for a, b in zip(removed, removed[1:], strict=False)]
    assert min(gaps) >= 1.0 - engine.simulation.delta_time() - 1e-6


def test_issue_15_exit_is_reached_by_agents_of_the_default_radius():
    data = json.loads((FIXTURES / "issue_15_narrow_exit.json").read_text())
    data["agent_profiles"]["profile_0"]["radius"]["mean"] = 0.2
    # The fixture's start area is too small for an agent of this radius.
    data["start_areas"]["jps-distributions_0"]["boundary"] = _rect(0, 0.5, 1, 1.5)
    engine = _run(data)

    assert engine.counts()["evacuated"] == 1
    assert engine.time < 30


REGION = Polygon(_rect(0, 0, WIDTH, 10))


def test_a_deep_enough_area_is_handed_over_unchanged():
    boundary = _rect(WIDTH - 1, 4, WIDTH, 6)

    assert target_area_boundaries(boundary, REGION, 0.45, 0.2) == [boundary]


@pytest.mark.parametrize(
    "boundary",
    [_rect(WIDTH - 1, 4, WIDTH, 4.4), _rect(10, 4, 12, 4.4)],
    ids=["narrow door at a wall", "narrow strip in open floor"],
)
def test_a_narrow_area_agents_can_stand_in_is_handed_over_unchanged(boundary):
    assert target_area_boundaries(boundary, REGION, 0.45, 0.2) == [boundary]


def test_a_thin_area_is_thickened_across_its_thin_side_only():
    (grown,) = target_area_boundaries(_rect(WIDTH - 0.1, 4, WIDTH, 6), REGION, 0.45, 0.2)

    minx, miny, maxx, maxy = Polygon(grown).bounds
    assert (miny, maxy) == pytest.approx((4, 6))
    assert maxx == pytest.approx(WIDTH)
    assert minx == pytest.approx(WIDTH - 0.65)


def test_a_thin_area_does_not_grow_through_a_wall_into_another_part_of_its_region():
    # A 0.2 m thick wall at x = 10 splits the room up to y = 9.
    region = Polygon(_rect(0, 0, WIDTH, 10), [_rect(10, 0.5, 10.2, 9)])
    grown = target_area_boundaries(_rect(9.9, 4, 10, 6), region, 0.45, 0.2)

    assert all(Polygon(boundary).bounds[2] <= 10 + 1e-9 for boundary in grown)


WALL = _rect(10, 0.5, 10.2, 9)


def test_a_thin_area_does_not_grow_round_the_end_of_a_wall():
    # The strip spans the end of the wall at y = 9.
    region = Polygon(_rect(0, 0, WIDTH, 10), [WALL])
    grown = target_area_boundaries(_rect(9.9, 7.5, 10, 9.5), region, 0.45, 0.2)

    behind = Polygon(_rect(10.2, 0.5, WIDTH, 9))
    assert sum(Polygon(boundary).intersection(behind).area for boundary in grown) < 0.03


def test_agents_behind_a_wall_walk_round_it_to_a_thin_exit_at_its_end():
    data = _room("CollisionFreeSpeedModel", 0.1, 10)
    data["geometry"]["regions"][0]["holes"] = [WALL]
    data["exits"] = {"main": _area(_rect(9.9, 7.5, 10, 9.5))}
    data["start_areas"]["hall"]["boundary"] = _rect(12, 1, 18, 6)
    engine = Engine(data, seed=None, dt=None, writer=None)
    last = {}
    while not engine.finished:
        last.update({a.id: (a.location.x, a.location.y) for a in engine.simulation.agents()})
        engine.step()

    assert engine.counts()["evacuated"] == 10
    assert all(y > 8.9 or x < 10.1 for x, y in last.values()), sorted(last.values())


def _diagonal_strip(depth):
    # Along the wall from (16.1, 10) to (20.1, 6), on the room's side.
    nx, ny = -(2**-0.5), -(2**-0.5)
    a, b = (16.1, 10), (20.1, 6)
    return [
        list(a),
        list(b),
        [b[0] + nx * depth, b[1] + ny * depth],
        [a[0] + nx * depth, a[1] + ny * depth],
    ]


EXITS_AT_WALLS = {
    "west": (_rect(0, 4, 0.1, 6), []),
    "north": (_rect(9, 9.9, 11, 10), []),
    "south": (_rect(9, 0, 11, 0.1), []),
    "diagonal": (_diagonal_strip(0.1), []),
    "column in front": (_rect(WIDTH - 0.1, 4, WIDTH, 6), [_rect(19.3, 4.8, 19.6, 5.2)]),
}


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("name", EXITS_AT_WALLS)
def test_agents_leave_through_thin_exits_at_other_walls(model, name):
    exit_area, holes = EXITS_AT_WALLS[name]
    data = _room(model, 0.1, 10)
    data["geometry"]["regions"][0]["holes"] = holes
    if name == "diagonal":
        data["geometry"]["regions"][0]["boundary"] = [
            [0, 0],
            [WIDTH, 0],
            [WIDTH, 6],
            [16.1, 10],
            [0, 10],
        ]
    data["exits"] = {"main": _area(exit_area)}
    data["start_areas"]["hall"]["boundary"] = _rect(6, 3, 12, 7)
    engine = _run(data)

    assert engine.counts()["evacuated"] == 10


def test_widened_areas_leave_the_document_unchanged():
    data = _room("CollisionFreeSpeedModel", 0.1, 1, max_time=60)
    before = copy.deepcopy(data)
    _run(data)

    assert data == before
