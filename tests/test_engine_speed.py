"""Speed zones and pre-movement on the native engine."""

import numpy as np
import pytest
from format_helpers import bare_document, read_valid
from shapely.geometry import Point, Polygon

from jupedsim_scenarios import Scenario, run_scenario
from jupedsim_scenarios.engine import Engine

DT = 0.01
SPEED = 1.2
MODELS = ["CollisionFreeSpeedModel", "SocialForceModel"]


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _constant_agents(data, speed=SPEED):
    data["model"]["agent_defaults"] = {"radius": 0.2, "desired_speed": speed}


def _corridor(model="CollisionFreeSpeedModel", number=4):
    """A 40 m corridor, walked from left to right by agents of one speed."""
    data = bare_document(40, 6, max_time=120)
    data["simulation"]["dt"] = DT
    data["model"]["type"] = model
    _constant_agents(data)
    data["exits"] = {"main": {"areas": [{"region": "floor", "boundary": _rect(39, 0, 40, 6)}]}}
    data["start_areas"] = {
        "hall": {
            "region": "floor",
            "boundary": _rect(1, 0.5, 5, 5.3),
            "initial": {"number": number},
        }
    }
    return data


def _drive(data, on_step):
    engine = Engine(data, seed=None, dt=None, writer=None)
    on_step(engine)
    while not engine.finished:
        engine.step()
        on_step(engine)
    return engine


def _speeds(table, x0, x1):
    """Walking speeds of all agents over the frames they spend between x0 and x1."""
    speeds = []
    for _, rows in table.sort_values("frame").groupby("id"):
        step = np.hypot(np.diff(rows["x"]), np.diff(rows["y"])) / DT
        inside = ((rows["x"] > x0) & (rows["x"] < x1)).to_numpy()[1:]
        speeds.extend(step[inside])
    return float(np.mean(speeds))


@pytest.mark.parametrize("model", MODELS)
def test_a_zone_halves_the_speed_inside_and_restores_it_after(model):
    data = _corridor(model)
    data["zones"] = {
        "slow": {"region": "floor", "speed_factor": 0.5, "boundary": _rect(15, 0, 25, 6)}
    }

    result = run_scenario(Scenario(data), engine="native", every_nth_frame=1)
    table = result.trajectory_dataframe()

    assert result.success and result.agents_evacuated == 4
    # Away from the zone's edges, where agents speed up or slow down.
    before, inside, after = _speeds(table, 8, 13), _speeds(table, 17, 23), _speeds(table, 27, 33)
    assert before == pytest.approx(SPEED, rel=0.1)
    assert inside == pytest.approx(0.5 * before, rel=0.1)
    assert after == pytest.approx(before, rel=0.1)


def _apart(data, premovement):
    """Six single-agent start areas, far enough apart that no agent pushes another."""
    data["start_areas"] = {
        f"spot{i}": {
            "region": "floor",
            "boundary": _rect(x, y, x + 0.6, y + 0.6),
            "initial": {"number": 1},
            "premovement": premovement,
        }
        for i, (x, y) in enumerate((x, y) for x in (2, 4, 6) for y in (1.5, 3.7))
    }


@pytest.mark.parametrize("model", MODELS)
def test_no_agent_moves_before_its_premovement_time(model):
    data = _corridor(model)
    _apart(data, {"distribution": "uniform", "a": 10.0, "b": 12.0})

    result = run_scenario(Scenario(data), engine="native", every_nth_frame=1)
    table = result.trajectory_dataframe()

    assert result.success and result.agents_evacuated == 6
    for _, rows in table.sort_values("frame").groupby("id"):
        moved = np.hypot(rows["x"] - rows["x"].iloc[0], rows["y"] - rows["y"].iloc[0])
        time = rows["frame"] * DT
        assert moved[time < 10.0].max() <= 0.3
        assert moved[time < 14.0].max() > 1.0


def _desired(engine):
    """JuPedSim id to (region name, x, y, desired speed) of every agent."""
    names = engine.region_names
    return {
        agent.id: (
            names[agent.location.region_id],
            agent.location.x,
            agent.location.y,
            agent.state.desired_speed,
        )
        for agent in engine.simulation.agents()
    }


def test_an_agent_released_inside_a_zone_walks_at_the_zone_speed():
    data = _corridor()
    zone = _rect(0, 0, 12, 6)
    data["zones"] = {"slow": {"region": "floor", "speed_factor": 0.5, "boundary": zone}}
    data["start_areas"]["hall"]["premovement"] = {"distribution": "uniform", "a": 2.0, "b": 3.0}
    deep = Polygon(zone).buffer(-0.5)
    seen = []

    def check(engine):
        for _, x, y, speed in _desired(engine).values():
            if engine.time < 2.0:
                assert speed == 0.0
            elif engine.time > 3.0 + DT and deep.contains(Point(x, y)):
                assert speed == pytest.approx(0.5 * SPEED)
                seen.append(speed)

    engine = _drive(data, check)

    assert engine.counts()["evacuated"] == 4
    assert seen


def test_an_agent_whose_wait_ends_inside_a_zone_walks_at_the_zone_speed():
    data = _corridor()
    desk = _rect(10, 1, 12, 5)
    zone = _rect(8, 0, 16, 6)
    data["waypoints"] = {
        "desk": {
            "areas": [{"region": "floor", "boundary": desk}],
            "waiting_time": {"distribution": "constant", "mean": 2.0},
        }
    }
    data["routes"] = {"via_desk": {"targets": ["desk", "main"]}}
    data["start_areas"]["hall"]["routes"] = [{"route": "via_desk", "weight": 1.0}]
    data["zones"] = {"slow": {"region": "floor", "speed_factor": 0.5, "boundary": zone}}
    deep = Polygon(zone).buffer(-0.5)
    after_wait = set()

    def check(engine):
        for agent in engine.simulation.agents():
            here = Point(agent.location.x, agent.location.y)
            if not deep.contains(here):
                continue
            assert agent.state.desired_speed == pytest.approx(0.5 * SPEED)
            if getattr(agent.current_target, "name", None) == "main":
                after_wait.add(agent.id)

    engine = _drive(data, check)

    assert engine.counts()["evacuated"] == 4
    assert len(after_wait) == 4


def _staircase(*areas):
    """The staircase geometry with plain start areas of agents of one speed."""
    data = read_valid("staircase")
    for key in ("waypoints", "zones", "routes"):
        del data[key]
    _constant_agents(data)
    data["start_areas"] = {
        name: {"region": region, "boundary": _rect(1, 14, 6, 19), "initial": {"number": 5}}
        for name, region in areas
    }
    return data


def test_where_zones_overlap_the_factor_furthest_from_one_wins_up_to_three():
    data = _corridor()
    data["zones"] = {
        "slow": {"region": "floor", "speed_factor": 0.8, "boundary": _rect(10, 0, 30, 6)},
        "fast": {"region": "floor", "speed_factor": 1.5, "boundary": _rect(14, 0, 18, 6)},
        "rush": {"region": "floor", "speed_factor": 4.0, "boundary": _rect(24, 0, 27, 6)},
    }
    # Half a metre clear of every zone edge.
    factors = [(10.5, 13.5, 0.8), (14.5, 17.5, 1.5), (18.5, 23.5, 0.8), (24.5, 26.5, 3.0)]
    seen = set()

    def check(engine):
        for _, x, _, speed in _desired(engine).values():
            factor = next((f for x0, x1, f in factors if x0 < x < x1), None)
            if factor is not None:
                assert speed == pytest.approx(factor * SPEED)
                seen.add(factor)

    engine = _drive(data, check)

    assert engine.counts()["evacuated"] == 4
    assert seen == {1.5, 3.0, 0.8}


def test_a_zone_on_the_lower_stair_slows_agents_there_only():
    data = _staircase(("office", "upper"))
    data["zones"] = {"slow_on_stair": {"region": "stair_lower", "speed_factor": 0.6}}
    regions = set()

    def check(engine):
        for region, _, _, speed in _desired(engine).values():
            regions.add(region)
            factor = 0.6 if region == "stair_lower" else 1.0
            assert speed == pytest.approx(factor * SPEED)

    engine = _drive(data, check)

    assert engine.counts()["evacuated"] == 5
    assert regions == {"upper", "stair_upper", "landing", "stair_lower", "ground"}


def test_a_zone_on_one_floor_keeps_the_speed_on_the_floor_above():
    data = _staircase(("lobby", "ground"), ("office", "upper"))
    data["exits"]["street"]["areas"].append({"region": "upper", "boundary": _rect(0, 9, 1, 11)})
    data["zones"] = {"slow": {"region": "ground", "speed_factor": 0.5}}
    regions = set()

    def check(engine):
        for region, _, _, speed in _desired(engine).values():
            regions.add(region)
            factor = 0.5 if region == "ground" else 1.0
            assert speed == pytest.approx(factor * SPEED)

    engine = _drive(data, check)

    assert engine.counts()["evacuated"] == 10
    assert regions == {"ground", "upper"}
