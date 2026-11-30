"""Arrivals come per window: evenly spaced inside it, never between windows."""

from __future__ import annotations

import math

import pytest
from format_helpers import read_valid, run_engine

from jupedsim_scenarios import Scenario, ScenarioRunner, run_scenario
from jupedsim_scenarios.direct_steering_runtime import extract_agent_xy, get_agent_desired_speed
from jupedsim_scenarios.engine_input import to_engine_input
from jupedsim_scenarios.simulation_init import arrival_times

# Holds one agent of radius 0.2 m: the centre needs 0.2 m wall clearance.
ONE_AGENT_BOX = [[1.0, 2.25], [1.5, 2.25], [1.5, 2.75], [1.0, 2.75]]
STRICT_ERROR = "strict arrival is not created at its due time"


def run_and_record(scenario, until: float) -> tuple[list[float], int]:
    """Run to ``until`` and return each agent's creation time and the total.

    Agents are created at the end of a step, after JuPedSim has moved the
    others, so the creation time is the simulation time after the step in
    which an agent first shows up (0 for the agents there before the first
    step). Times are in agent id order, which is creation order.
    """
    created: dict[int, float] = {}
    with ScenarioRunner(scenario, seed=1) as runner:
        _record_new_agents(runner, created)
        while runner.elapsed_time < until:
            runner.step()
            _record_new_agents(runner, created)
        result = runner.result()
    result.cleanup()
    return [created[i] for i in sorted(created)], result.total_agents


def _record_new_agents(runner, created: dict[int, float]) -> None:
    """Note the current time for every agent not seen before."""
    for agent in runner.agents():
        created.setdefault(agent.id, round(runner.elapsed_time, 6))


def slow_one_agent_area(arrivals: list[dict]) -> dict:
    """two_windows with a start area for one agent, left at 0.1 m/s."""
    data = read_valid("two_windows")
    data["simulation"]["max_time"] = 60.0
    data["agent_profiles"] = {
        "slow": {
            "radius": {"distribution": "constant", "mean": 0.2},
            "desired_speed": {"distribution": "constant", "mean": 0.1},
        }
    }
    area = data["start_areas"]["source"]
    area["boundary"] = ONE_AGENT_BOX
    area["arrivals"] = arrivals
    area["profiles"] = [{"profile": "slow", "share": 1.0}]
    return data


def test_arrival_times_are_half_open_and_evenly_spaced():
    windows = [{"flow_start_time": 0, "flow_end_time": 5, "number": 5},
               {"flow_start_time": 65, "flow_end_time": 70, "number": 5}]
    assert arrival_times(windows) == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]


def test_one_window_keeps_the_single_frequency_spacing():
    window = {"flow_start_time": 0, "flow_end_time": 8, "number": 30}
    assert arrival_times([window]) == [k * (8 / 30) for k in range(30)]


def test_no_arrival_between_two_windows():
    pytest.importorskip("jupedsim")
    created, total = run_and_record(Scenario(raw=read_valid("two_windows")), until=72)
    assert created == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]
    assert total == 10


def test_windows_hold_on_a_route_too():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    data["routes"] = {"r": {"targets": ["main"]}}
    data["start_areas"]["source"]["routes"] = [{"route": "r", "weight": 1}]
    created, _ = run_and_record(Scenario(raw=data), until=72)
    assert created == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]


def test_blocked_arrival_waits_and_never_comes_early():
    pytest.importorskip("jupedsim")
    arrivals = [{"start": 0, "end": 6, "number": 6}]
    due = arrival_times([{"flow_start_time": 0, "flow_end_time": 6, "number": 6}])
    created, total = run_and_record(Scenario(raw=slow_one_agent_area(arrivals)), until=60)
    assert len(created) == total > 1
    assert all(c >= d for c, d in zip(created, due, strict=False))
    assert all(a < b for a, b in zip(created, created[1:], strict=False))
    assert any(c > d + 0.5 for c, d in zip(created, due, strict=False))


def test_arrivals_still_waiting_at_max_time_are_not_counted():
    pytest.importorskip("jupedsim")
    data = slow_one_agent_area([{"start": 0, "end": 6, "number": 6}])
    data["simulation"]["max_time"] = 10.0
    result = run_scenario(Scenario(raw=data), seed=1)
    try:
        assert result.total_agents < 6
        assert result.total_agents == result.trajectory_dataframe()["id"].nunique()
    finally:
        result.cleanup()


def test_run_with_arrivals_not_created_is_not_a_success():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    data["simulation"]["max_time"] = 30.0
    data["start_areas"]["source"]["initial"] = {"number": 3}
    data["start_areas"]["source"]["arrivals"] = [
        {"start": 0, "end": 5, "number": 5},
        {"start": 25, "end": 35, "number": 10},
    ]
    result = run_scenario(Scenario(raw=data), seed=1)
    result.cleanup()
    assert result.metrics["status"] == "timeout"
    assert result.success is False
    assert result.arrivals_not_created == 5
    assert result.total_agents == 13
    assert result.metrics["all_evacuated"] is False


def test_strict_window_fails_when_blocked_at_its_due_time():
    pytest.importorskip("jupedsim")
    arrivals = [{"start": 0, "end": 4, "number": 4, "strict": True}]
    with pytest.raises(RuntimeError, match=STRICT_ERROR):
        run_scenario(Scenario(raw=slow_one_agent_area(arrivals)), seed=1)


def test_strict_window_does_not_make_the_next_window_strict():
    pytest.importorskip("jupedsim")
    arrivals = [
        {"start": 0, "end": 1, "number": 1, "strict": True},
        {"start": 1, "end": 5, "number": 4},
    ]
    created, _ = run_and_record(Scenario(raw=slow_one_agent_area(arrivals)), until=30)
    assert created[0] == 0
    assert any(c > d + 0.5 for c, d in zip(created[1:], [1, 2, 3, 4], strict=False))


def test_strict_arrival_behind_a_backlog_fails():
    pytest.importorskip("jupedsim")
    # Non-strict arrivals due at 0, 1, 2 are created at about 0, 4 and 9 s,
    # so the strict arrival due at 5 s waits behind the one due at 2 s.
    arrivals = [
        {"start": 0, "end": 3, "number": 3},
        {"start": 5, "end": 6, "number": 1, "strict": True},
    ]
    with pytest.raises(RuntimeError, match=rf"at time 5\.00s: a {STRICT_ERROR}"):
        run_scenario(Scenario(raw=slow_one_agent_area(arrivals)), seed=1)


def area_with_initial_and_arrivals(with_route: bool) -> dict:
    data = read_valid("two_windows")
    data["agent_profiles"] = {
        "p": {
            "radius": {"distribution": "constant", "mean": 0.2},
            "desired_speed": {"distribution": "gaussian", "mean": 1.3, "std": 0.2},
        }
    }
    area = data["start_areas"]["source"]
    area["profiles"] = [{"profile": "p", "share": 1.0}]
    area["initial"] = {"number": 3}
    area["arrivals"] = [{"start": 5, "end": 8, "number": 3}]
    if with_route:
        data["routes"] = {"r": {"targets": ["main"]}}
        area["routes"] = [{"route": "r", "weight": 1}]
    return data


def desired_speeds(data: dict, until: float) -> list[float]:
    """Each agent's desired speed when first seen, in creation order."""
    speeds: dict[int, float] = {}
    with ScenarioRunner(Scenario(raw=data), seed=1) as runner:
        while runner.elapsed_time < until:
            runner.step()
            for agent in runner.agents():
                speeds.setdefault(agent.id, get_agent_desired_speed(agent))
        runner.result().cleanup()
    return [speeds[i] for i in sorted(speeds)]


@pytest.mark.parametrize("with_route", [True, False], ids=["journeys", "fallback"])
def test_initial_agents_and_arrivals_draw_apart(with_route):
    pytest.importorskip("jupedsim")
    data = area_with_initial_and_arrivals(with_route)
    speeds = desired_speeds(data, until=9)
    assert len(speeds) == 6
    assert speeds[:3] != speeds[3:]
    assert desired_speeds(data, until=9) == speeds


@pytest.mark.skip(reason="steering engine, removed with it")
def test_area_level_strict_spawning_makes_every_window_strict():
    pytest.importorskip("jupedsim")
    arrivals = [
        {"start": 0, "end": 1, "number": 1},
        {"start": 1, "end": 5, "number": 4},
    ]
    # The area-level flag exists only in the engine input; v3 marks windows.
    engine, wkt = to_engine_input(slow_one_agent_area(arrivals))
    for dist in engine["distributions"].values():
        dist["parameters"]["strict_spawning"] = True
    with pytest.raises(RuntimeError, match=STRICT_ERROR):
        run_engine(engine, wkt, seed=1)


def test_initial_and_arrivals_add_up():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    area = data["start_areas"]["source"]
    area["initial"] = {"number": 3}
    area["arrivals"] = [
        {"start": 5, "end": 7, "number": 2},
        {"start": 20, "end": 22, "number": 2},
    ]
    created, total = run_and_record(Scenario(raw=data), until=25)
    assert total == 7
    assert created == [0, 0, 0, 5, 6, 20, 21]


def test_non_strict_window_below_one_step_spacing_waits_one_per_step():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    data["start_areas"]["source"]["boundary"] = [[1, 0.5], [9, 0.5], [9, 4.5], [1, 4.5]]
    data["start_areas"]["source"]["arrivals"] = [{"start": 0, "end": 0.1, "number": 30}]
    due = arrival_times([{"flow_start_time": 0, "flow_end_time": 0.1, "number": 30}])
    created, total = run_and_record(Scenario(raw=data), until=1)
    assert total == 30
    assert created == [round(k * 0.01, 6) for k in range(30)]
    assert all(c >= d - 1e-9 for c, d in zip(created, due, strict=True))


def test_strict_window_below_one_step_spacing_is_rejected():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    data["start_areas"]["source"]["arrivals"] = [
        {"start": 0, "end": 0.1, "number": 30, "strict": True}
    ]
    with pytest.raises(ValueError, match=r"apart, below the time step dt=0\.01 s"):
        run_scenario(Scenario(raw=data), seed=1)


def first_moves(data: dict, until: float) -> tuple[list[tuple[float, float]], list[float]]:
    """Per agent in creation order: (creation time, time it is first 0.3 m
    from where it began), and its pre-movement time counted from creation."""
    start: dict[int, tuple[float, float, float]] = {}
    moved: dict[int, float] = {}
    with ScenarioRunner(Scenario(raw=data), seed=1) as runner:
        while runner.elapsed_time < until:
            before = runner.elapsed_time
            runner.step()
            for agent in runner.agents():
                x, y = extract_agent_xy(agent)
                start.setdefault(agent.id, (round(before, 6), x, y))
                t0, x0, y0 = start[agent.id]
                if agent.id not in moved and math.hypot(x - x0, y - y0) > 0.3:
                    moved[agent.id] = runner.elapsed_time
        releases = runner._premovement_times
        runner.result().cleanup()
    ids = sorted(start)
    moves = [(start[i][0], moved.get(i, math.inf)) for i in ids]
    waits = [round(releases[i]["premovement_time"] - start[i][0], 9) for i in ids]
    return moves, waits


@pytest.mark.skip(reason="steering engine, removed with it")
def test_arrivals_wait_their_premovement_from_creation():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    area = data["start_areas"]["source"]
    area["initial"] = {"number": 2}
    area["premovement"] = {"distribution": "uniform", "a": 10.0, "b": 10.5}
    moves, waits = first_moves(data, until=82)
    assert len(moves) == 12
    assert all(10.0 <= w <= 10.5 for w in waits)
    assert all(moved >= created + 10.0 for created, moved in moves)
    assert all(moved < math.inf for _, moved in moves)
    # Exit targets are seeded from jupedsim's process-wide agent ids, so a
    # second run in this process may move one step apart; the pre-movement
    # times drawn for the same seed must be identical.
    assert first_moves(data, until=82)[1] == waits


def routed_arrivals(arrivals: list[dict], boundary: list | None = None) -> dict:
    """waiting_corridor (a start area with a route) with arrivals only."""
    data = read_valid("waiting_corridor")
    area = data["start_areas"]["hall"]
    area.pop("initial")
    area["arrivals"] = arrivals
    if boundary is not None:
        area["boundary"] = boundary
    return data


def test_strict_window_below_one_step_spacing_is_rejected_on_a_route():
    pytest.importorskip("jupedsim")
    data = routed_arrivals([{"start": 0, "end": 0.005, "number": 5, "strict": True}])
    with pytest.raises(ValueError, match=r"start_areas\.hall\.arrivals\[0\]: strict window .* below the time step"):
        run_scenario(Scenario(raw=data), seed=1)


def test_start_area_too_narrow_for_one_agent_stops_the_run():
    pytest.importorskip("jupedsim")
    sliver = [[1, 1], [4, 1], [4, 1.1], [1, 1.1]]
    data = routed_arrivals([{"start": 0, "end": 5, "number": 5}], boundary=sliver)
    with pytest.raises(ValueError, match="wide enough for one agent"):
        run_scenario(Scenario(raw=data), seed=1)


def _failing_add(message: str):
    import jupedsim as jps

    def add(simulation, position, state):
        raise jps.SimulationError(message)

    return add


@pytest.mark.skip(reason="steering engine, removed with it")
def test_arrival_placement_error_other_than_no_room_propagates(monkeypatch):
    pytest.importorskip("jupedsim")
    from jupedsim_scenarios import runner

    message = "Model constraint violation: radius 9 not in allowed range, radius needs to be in (0,2]"
    monkeypatch.setattr(runner, "add_steered_agent", _failing_add(message))
    with pytest.raises(Exception, match="not in allowed range"):
        run_scenario(Scenario(raw=read_valid("two_windows")), seed=1)


@pytest.mark.skip(reason="steering engine, removed with it")
def test_arrival_without_room_waits(monkeypatch):
    pytest.importorskip("jupedsim")
    from jupedsim_scenarios import runner

    message = "Model constraint violation: Agent (1, 1) too close to agent (1, 1.1): distance 0.1"
    monkeypatch.setattr(runner, "add_steered_agent", _failing_add(message))
    data = read_valid("two_windows")
    data["simulation"]["max_time"] = 2.0
    data["start_areas"]["source"]["arrivals"] = [{"start": 0, "end": 5, "number": 5}]
    result = run_scenario(Scenario(raw=data), seed=1)
    result.cleanup()
    assert result.total_agents == 0
    assert result.arrivals_not_created == 5
