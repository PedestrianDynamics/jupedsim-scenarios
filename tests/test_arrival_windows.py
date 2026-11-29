"""Arrivals come per window: evenly spaced inside it, never between windows."""

from __future__ import annotations

import pytest
from format_helpers import read_valid, scenario_from

from jupedsim_scenarios import ScenarioRunner, run_scenario
from jupedsim_scenarios.direct_steering_runtime import get_agent_desired_speed
from jupedsim_scenarios.simulation_init import arrival_times

# Holds one agent of radius 0.2 m: the centre needs 0.2 m wall clearance.
ONE_AGENT_BOX = [[1.0, 2.25], [1.5, 2.25], [1.5, 2.75], [1.0, 2.75]]
STRICT_ERROR = "strict arrival is not created at its due time"


def run_and_record(scenario, until: float) -> tuple[list[float], int]:
    """Run to ``until`` and return each agent's creation time and the total.

    An agent created in a step shows up after it, so the creation time is
    the simulation time before that step. Times are in agent id order,
    which is creation order.
    """
    created: dict[int, float] = {}
    with ScenarioRunner(scenario, seed=1) as runner:
        while runner.elapsed_time < until:
            before = runner.elapsed_time
            runner.step()
            for agent in runner.agents():
                created.setdefault(agent.id, round(before, 6))
        result = runner.result()
    result.cleanup()
    return [created[i] for i in sorted(created)], result.total_agents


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
    created, total = run_and_record(scenario_from(read_valid("two_windows")), until=72)
    assert created == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]
    assert total == 10


def test_windows_hold_on_a_route_too():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    data["routes"] = {"r": {"targets": ["main"]}}
    data["start_areas"]["source"]["routes"] = [{"route": "r", "weight": 1}]
    created, _ = run_and_record(scenario_from(data), until=72)
    assert created == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]


def test_blocked_arrival_waits_and_never_comes_early():
    pytest.importorskip("jupedsim")
    arrivals = [{"start": 0, "end": 6, "number": 6}]
    due = arrival_times([{"flow_start_time": 0, "flow_end_time": 6, "number": 6}])
    created, total = run_and_record(scenario_from(slow_one_agent_area(arrivals)), until=60)
    assert len(created) == total > 1
    assert all(c >= d for c, d in zip(created, due, strict=False))
    assert all(a < b for a, b in zip(created, created[1:], strict=False))
    assert any(c > d + 0.5 for c, d in zip(created, due, strict=False))


def test_arrivals_still_waiting_at_max_time_are_not_counted():
    pytest.importorskip("jupedsim")
    data = slow_one_agent_area([{"start": 0, "end": 6, "number": 6}])
    data["simulation"]["max_time"] = 10.0
    result = run_scenario(scenario_from(data), seed=1)
    try:
        assert result.total_agents < 6
        assert result.total_agents == result.trajectory_dataframe()["id"].nunique()
    finally:
        result.cleanup()


def test_strict_window_fails_when_blocked_at_its_due_time():
    pytest.importorskip("jupedsim")
    arrivals = [{"start": 0, "end": 4, "number": 4, "strict": True}]
    with pytest.raises(Exception, match=STRICT_ERROR):
        run_scenario(scenario_from(slow_one_agent_area(arrivals)), seed=1)


def test_strict_window_does_not_make_the_next_window_strict():
    pytest.importorskip("jupedsim")
    arrivals = [
        {"start": 0, "end": 1, "number": 1, "strict": True},
        {"start": 1, "end": 5, "number": 4},
    ]
    created, _ = run_and_record(scenario_from(slow_one_agent_area(arrivals)), until=30)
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
    with pytest.raises(Exception, match=rf"at time 5\.00s: a {STRICT_ERROR}"):
        run_scenario(scenario_from(slow_one_agent_area(arrivals)), seed=1)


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
    with ScenarioRunner(scenario_from(data), seed=1) as runner:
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


def test_area_level_strict_spawning_makes_every_window_strict():
    pytest.importorskip("jupedsim")
    arrivals = [
        {"start": 0, "end": 1, "number": 1},
        {"start": 1, "end": 5, "number": 4},
    ]
    scenario = scenario_from(slow_one_agent_area(arrivals))
    for dist in scenario.raw["distributions"].values():
        dist["parameters"]["strict_spawning"] = True
    with pytest.raises(Exception, match=STRICT_ERROR):
        run_scenario(scenario, seed=1)


def test_initial_and_arrivals_add_up():
    pytest.importorskip("jupedsim")
    data = read_valid("two_windows")
    area = data["start_areas"]["source"]
    area["initial"] = {"number": 3}
    area["arrivals"] = [
        {"start": 5, "end": 7, "number": 2},
        {"start": 20, "end": 22, "number": 2},
    ]
    created, total = run_and_record(scenario_from(data), until=25)
    assert total == 7
    assert created == [0, 0, 0, 5, 6, 20, 21]
