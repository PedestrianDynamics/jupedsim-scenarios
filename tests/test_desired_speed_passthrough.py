"""The desired speed of add_start_area and set_agent_params reaches the agents (#73)."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("jupedsim")

from format_helpers import bare_document

from jupedsim_scenarios import Scenario, ScenarioRunner, run_scenario


def test_add_start_area_mean_reaches_agents_end_to_end():
    # Speed set ONLY via add_start_area: a slow crowd must take measurably
    # longer than a fast one.
    def evac(desired_speed):
        s = Scenario(raw=bare_document(20, 5, seed=7, max_time=120))
        s.add_start_area(
            [(0.5, 0.5), (4, 0.5), (4, 4.5), (0.5, 4.5)],
            number=8,
            desired_speed=desired_speed,
        )
        s.add_exit([(19.5, 1), (20, 1), (20, 4), (19.5, 4)])
        result = run_scenario(s, seed=7)
        t = result.evacuation_time
        result.cleanup()
        return t

    slow, fast = evac(0.6), evac(1.5)
    assert slow > fast * 1.5, (slow, fast)


def _speeds(configure) -> np.ndarray:
    """Desired speeds of the 100 agents a start area set up by ``configure`` places."""
    s = Scenario(raw=bare_document(20, 10, seed=7, max_time=60))
    configure(s)
    s.add_exit([(19.5, 4), (20, 4), (20, 6), (19.5, 6)])
    with ScenarioRunner(s, seed=7) as runner:
        speeds = [agent.state.desired_speed for agent in runner.agents()]
        result = runner.result()
    result.cleanup()
    assert len(speeds) == 100
    return np.asarray(speeds, dtype=float)


AREA = [(0.5, 0.5), (9.5, 0.5), (9.5, 9.5), (0.5, 9.5)]
SPREAD = {
    "desired_speed": 1.0,
    "desired_speed_std": 0.3,
    "desired_speed_distribution": "gaussian",
}


def test_add_start_area_spread_reaches_agents():
    speeds = _speeds(lambda s: s.add_start_area(AREA, number=100, **SPREAD))
    assert speeds.mean() == pytest.approx(1.0, abs=0.1)
    assert speeds.std() == pytest.approx(0.3, abs=0.1)


def test_set_agent_params_spread_reaches_agents():
    def configure(s):
        s.add_start_area(AREA, number=100)
        s.set_agent_params(0, **SPREAD)

    speeds = _speeds(configure)
    assert speeds.mean() == pytest.approx(1.0, abs=0.1)
    assert speeds.std() == pytest.approx(0.3, abs=0.1)


def test_constant_speed_has_no_spread():
    speeds = _speeds(lambda s: s.add_start_area(AREA, number=100, desired_speed=1.0))
    assert set(speeds) == {1.0}
