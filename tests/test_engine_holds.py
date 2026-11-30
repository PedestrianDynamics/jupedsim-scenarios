"""Waiting at waypoints and throughput limits on the native engine."""

import copy
import random
from collections import defaultdict

import pytest
from format_helpers import bare_document, read_valid
from shapely.geometry import Point, Polygon

from jupedsim_scenarios import Scenario, run_scenario
from jupedsim_scenarios.behaviours import Holds, sample_wait, wait_seed
from jupedsim_scenarios.engine import Engine

DT = 0.01


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _area(boundary, region="floor"):
    return {"areas": [{"region": region, "boundary": boundary}]}


def _name(target):
    return getattr(target, "name", None)


class _Log:
    """What happened to every agent, by run-local id, while the engine ran."""

    def __init__(self, area=None):
        self.reached = defaultdict(list)  # local id -> [(target name, time)]
        self.area = area  # the drawn area of the waiting waypoint, if any
        self.held_inside = defaultdict(list)  # local id -> [time] held inside ``area``
        self.heads = defaultdict(list)  # local id -> [(target name, time)] on each change
        self.removed = []  # [(local id, time)] in order
        self.gate_arrivals = []  # local ids reaching an unnamed target, in order

    def record(self, engine):
        sim = engine.simulation
        for removal in sim.removed_agents():
            local = engine.agent_ids[removal.agent_id]
            self.removed.append((local, removal.time))
        for record in sim.reached_targets():
            self._reached(engine.agent_ids[record.agent_id], record)
        for agent in sim.agents():
            self._heads(engine.agent_ids[agent.id], _name(agent.current_target), engine.time)
            self._held_inside(engine.agent_ids[agent.id], agent, engine.time)

    def _reached(self, local, record):
        if not hasattr(record.target, "description"):
            return  # a location the agent was steered to
        if record.target.name is None:
            self.gate_arrivals.append(local)
        self.reached[local].append((record.target.name, record.time))

    def _heads(self, local, name, time):
        if not self.heads[local] or self.heads[local][-1][0] != name:
            self.heads[local].append((name, time))

    def _held_inside(self, local, agent, time):
        # Held agents are steered to a location, which has no name.
        if self.area is None or _name(agent.current_target) is not None:
            return
        if self.area.contains(Point(agent.location.xy)):
            self.held_inside[local].append(time)

    def entered(self, local, reached):
        """First time at or after ``reached`` the held agent stood inside ``area``."""
        return min(time for time in self.held_inside[local] if time >= reached)

    def departures(self, local, target):
        """Times at which the agent turned to ``target``."""
        return [time for name, time in self.heads[local] if name == target]


def _drive(data, on_step=None, area=None):
    engine = Engine(data, seed=None, dt=None, writer=None)
    log = _Log(area)
    log.record(engine)
    while not engine.finished:
        engine.step()
        log.record(engine)
        if on_step:
            on_step(engine)
    return engine, log


def _corridor(length=30, width=6, max_time=200):
    data = bare_document(length, width, max_time=max_time)
    data["simulation"]["dt"] = DT
    data["exits"] = {"main": _area(_rect(length - 1, 2, length, 4))}
    return data


def _hall(boundary, number, route=None):
    hall = {"region": "floor", "boundary": boundary, "initial": {"number": number}}
    if route:
        hall["routes"] = [{"route": route, "weight": 1.0}]
    return hall


def test_agents_stay_inside_the_waiting_waypoint_for_its_time():
    data = read_valid("waiting_corridor")
    desk = Polygon(data["waypoints"]["desk"]["areas"][0]["boundary"])

    result = run_scenario(Scenario(data), every_nth_frame=1)
    table = result.trajectory_dataframe()

    assert result.success and result.agents_evacuated == 10
    inside = table[[desk.contains(Point(x, y)) for x, y in zip(table.x, table.y, strict=True)]]
    frames = inside.groupby("id")["frame"]
    assert len(frames) == 10
    assert ((frames.max() - frames.min()) * DT >= 5.0).all()


def _measured_waits(seed, spec):
    data = read_valid("waiting_corridor")
    data["simulation"]["seed"] = seed
    data["waypoints"]["desk"]["waiting_time"] = spec
    desk = Polygon(data["waypoints"]["desk"]["areas"][0]["boundary"])

    engine, log = _drive(data, area=desk)

    waits = {}
    for local in engine.agent_ids.values():
        [(name, arrived)] = log.reached[local][:1]
        assert name == "desk"
        [left] = log.departures(local, "main")
        waits[local] = left - log.entered(local, arrived)
    return waits


def test_gaussian_waits_are_the_sampled_ones():
    spec = {"distribution": "gaussian", "mean": 4.0, "std": 1.5}
    measured = {}
    for seed in (1, 2):
        waits = _measured_waits(seed, spec)
        expected = {
            local: sample_wait(spec, random.Random(wait_seed(seed, local, 0))) for local in waits
        }
        assert len(waits) == 10
        assert len({round(w, 2) for w in expected.values()}) == 10
        for local, wait in waits.items():
            assert wait == pytest.approx(expected[local], abs=2 * DT)
        measured[seed] = waits
    assert measured[1] != pytest.approx(measured[2], abs=0.1)


def test_a_wait_starts_once_the_agent_is_inside_the_area():
    data, desk = _offset_desk(3)

    engine, log = _drive(data, area=desk)

    delays = []
    for local in engine.agent_ids.values():
        [(name, reached)] = log.reached[local][:1]
        entered = log.entered(local, reached)
        [left] = log.departures(local, "main")
        assert left - entered == pytest.approx(5.0, abs=DT)
        delays.append(entered - reached)
    assert min(delays) >= 0
    assert max(delays) > 0.5


def test_a_crowded_waiting_waypoint_lets_every_agent_wait_and_leave():
    data = _corridor()
    data["waypoints"] = {
        "desk": {
            **_area(_rect(12, 2, 14, 4)),
            "waiting_time": {"distribution": "constant", "mean": 5.0},
        }
    }
    data["routes"] = {"r": {"targets": ["desk", "main"]}}
    data["start_areas"] = {"hall": _hall(_rect(1, 0.5, 7, 5.5), 30, "r")}
    desk = Polygon(_rect(12, 2, 14, 4))
    crowding = []

    def count(engine):
        # Held agents are steered to a location, which has no name.
        names = [(_name(a.current_target), a.location.xy) for a in engine.simulation.agents()]
        waiting = sum(name is None for name, _ in names)
        at_edge = sum(name == "desk" and desk.distance(Point(xy)) < 0.5 for name, xy in names)
        crowding.append((waiting, at_edge))

    engine, log = _drive(data, count)

    # The waypoint filled up: agents stood at its edge while it was full.
    assert any(waiting >= 8 and at_edge >= 4 for waiting, at_edge in crowding)
    assert engine.time < 200
    assert len(log.removed) == 30
    for local in engine.agent_ids.values():
        [(name, arrived)] = log.reached[local][:1]
        assert name == "desk"
        [left] = log.departures(local, "main")
        assert left - arrived >= 5.0 - DT


def _gaps(times):
    return [b - a for a, b in zip(times, times[1:], strict=False)]


def test_a_limited_exit_releases_one_agent_per_interval():
    data = _corridor(20, 6, max_time=120)
    data["exits"]["main"]["max_throughput"] = 0.5
    data["start_areas"] = {"hall": _hall(_rect(12, 1, 16, 5), 10)}

    engine, log = _drive(data)

    assert len(log.removed) == 10
    assert set(engine.exits_taken.values()) == {"main"}
    for gap in _gaps([time for _, time in log.removed]):
        assert gap == pytest.approx(2.0, abs=2 * DT)


def _gate(max_throughput):
    return Holds({"exits": {"main": {"max_throughput": max_throughput}}}, seed=1)


def _release_times(holds, dt, steps, queued=None):
    """Times of releases at each step; ``queued`` agents join at time 0."""
    for agent in range(queued or 0):
        holds.queue(agent, "main")
    return [k * dt for k in range(steps) for _ in holds.released(k * dt)]


@pytest.mark.parametrize("dt", [0.05, 0.01])
@pytest.mark.parametrize("max_throughput", [1.3, 3.0])
def test_a_standing_queue_is_released_at_the_declared_rate_on_average(dt, max_throughput):
    times = _release_times(_gate(max_throughput), dt, round(60 / dt), queued=200)
    releases = 100 if max_throughput > 2 else 30

    mean_gap = (times[releases] - times[0]) / releases
    assert mean_gap == pytest.approx(1 / max_throughput, rel=0.005)


def test_a_limit_shorter_than_a_step_releases_several_agents_per_step():
    times = _release_times(_gate(30.0), 0.05, 41, queued=200)

    assert times[0] == 0.0
    assert len(times) == pytest.approx(30 * 2.0, abs=2)


def test_the_first_agent_at_an_idle_gate_passes_at_once():
    holds = _gate(0.5)
    assert holds.released(0.0) == []
    assert holds.released(7.3) == []
    holds.queue(1, "main")

    assert holds.released(7.31) == [1]


def test_an_idle_gate_does_not_bank_releases():
    holds = _gate(1.0)
    holds.queue(1, "main")
    assert holds.released(0.0) == [1]
    for k in range(1, 1000):
        assert holds.released(k * 0.01) == []  # ten idle seconds
    for agent in range(2, 7):
        holds.queue(agent, "main")

    times = [t for t in (10.0 + k * 0.01 for k in range(500)) for _ in holds.released(t)]
    assert times[0] == pytest.approx(10.0)
    for gap in _gaps(times):
        assert gap == pytest.approx(1.0, abs=0.011)


def test_queued_agents_keep_their_exit_and_leave_in_arrival_order():
    data = _corridor(20, 10, max_time=120)
    data["exits"] = {
        "slow": {**_area(_rect(19, 2, 20, 4)), "max_throughput": 0.5},
        "fast": _area(_rect(19, 7, 20, 9)),
    }
    # Every agent is nearer to "slow"; "fast" stays free beside it.
    data["start_areas"] = {"hall": _hall(_rect(13, 0.5, 17, 3.5), 10)}

    engine, log = _drive(data)

    assert len(log.removed) == 10
    assert set(engine.exits_taken.values()) == {"slow"}
    assert log.gate_arrivals == [local for local, _ in log.removed]
    gate_times = [log.reached[local][0][1] for local in log.gate_arrivals]
    removal_times = [time for _, time in log.removed]
    # A queue formed: an agent reached the gate before the one ahead had left.
    assert any(gate_times[k] < removal_times[k - 1] for k in range(1, 10))
    for gap in _gaps(removal_times):
        assert gap >= 2.0 - 2 * DT


def test_a_limited_waypoint_sends_one_agent_per_interval_on():
    data = _corridor(30, 6, max_time=120)
    data["waypoints"] = {"pass": {**_area(_rect(12, 0, 14, 6)), "max_throughput": 1.0}}
    data["routes"] = {"r": {"targets": ["pass", "main"]}}
    data["start_areas"] = {"hall": _hall(_rect(8, 1, 11.5, 5), 10, "r")}

    engine, log = _drive(data)

    assert len(log.removed) == 10
    departures = sorted(log.departures(local, "main")[0] for local in engine.agent_ids.values())
    for gap in _gaps(departures):
        assert gap == pytest.approx(1.0, abs=2 * DT)


def test_an_agent_waits_at_each_visit_of_a_waypoint():
    data = _corridor(30, 10)
    data["waypoints"] = {
        "desk": {
            **_area(_rect(10, 0, 12, 10)),
            "waiting_time": {"distribution": "constant", "mean": 2.0},
        },
        "w2": _area(_rect(20, 0, 22, 10)),
    }
    data["routes"] = {"r": {"targets": ["desk", "w2", "desk", "main"]}}
    data["start_areas"] = {"hall": _hall(_rect(1, 2, 5, 7), 6, "r")}

    engine, log = _drive(data)

    assert len(log.removed) == 6
    for local in engine.agent_ids.values():
        desks = [time for name, time in log.reached[local] if name == "desk"]
        assert len(desks) == 2
        [to_w2] = log.departures(local, "w2")
        [to_main] = log.departures(local, "main")
        assert to_w2 - desks[0] >= 2.0 - DT
        assert to_main - desks[1] >= 2.0 - DT


def test_agents_still_held_at_max_time_count_as_remaining():
    data = read_valid("waiting_corridor")
    data["simulation"]["max_time"] = 9.0

    engine, _ = _drive(copy.deepcopy(data))
    result = run_scenario(Scenario(data))

    # Held agents are steered to a location, which has no name.
    assert any(_name(a.current_target) is None for a in engine.simulation.agents())
    assert result.metrics["status"] == "timeout"
    assert not result.success
    assert result.total_agents == 10
    assert result.agents_remaining > 0
    assert result.agents_evacuated + result.agents_remaining == result.total_agents


def _offset_desk(number):
    """The waiting corridor with the desk's edge off JuPedSim's 0.2 m
    floor-field lattice: agents reach the waypoint before they stand
    inside it as drawn."""
    data = read_valid("waiting_corridor")
    boundary = _rect(9.05, 1, 11.05, 4)
    data["waypoints"]["desk"]["areas"][0]["boundary"] = boundary
    data["start_areas"]["hall"]["initial"]["number"] = number
    return data, Polygon(boundary)


def test_agents_not_yet_inside_at_max_time_count_as_remaining():
    # Agent 2 reaches the desk at 6.46 s and stands inside it at 7.22 s.
    data, _ = _offset_desk(3)
    data["simulation"]["max_time"] = 7.0

    engine, log = _drive(copy.deepcopy(data))
    result = run_scenario(Scenario(data))

    assert all(log.reached[local] for local in engine.agent_ids.values())
    assert [engine.agent_ids[agent] for agent in engine._holds.entering] == [2]
    assert result.metrics["status"] == "timeout"
    assert result.agents_evacuated == 0
    assert result.agents_remaining == 3
