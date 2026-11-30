"""Flow arrivals draw a population profile once per arrival."""

from __future__ import annotations

import pathlib

import numpy as np
import pytest

pytest.importorskip("jupedsim")

from jupedsim_scenarios import ScenarioRunner, load_scenario
from jupedsim_scenarios.population import (
    GROUPS_KEY,
    _sample_agent_values_with_profiles,
    sample_flow_arrival,
)

FIXTURES = pathlib.Path(__file__).parent / "fixtures"

LEGACY = {
    "radius": 0.2,
    "radius_distribution": "gaussian",
    "radius_std": 0.03,
    "v0": 1.3,
    "v0_distribution": "gaussian",
    "v0_std": 0.2,
}


def _group(share, v0, radius=0.2):
    return {
        "share": share,
        "radius": radius,
        "radius_distribution": "constant",
        "radius_std": None,
        "v0": v0,
        "v0_distribution": "constant",
        "v0_std": None,
    }


def _stream(params, rng, n=20):
    return [sample_flow_arrival(params, rng) for _ in range(n)]


def _legacy_stream(params, rng, n=20):
    out = []
    for _ in range(n):
        r, v, _ = _sample_agent_values_with_profiles(params, 1, rng)
        out.append((float(r[0]), float(v[0])))
    return out


def test_legacy_flow_arrival_matches_0_9_1_stream():
    seq_a = _stream(LEGACY, np.random.RandomState(3))
    seq_b = _legacy_stream(LEGACY, np.random.RandomState(3))
    assert seq_a == seq_b


def test_single_group_flow_makes_no_profile_draw():
    params = {**LEGACY, GROUPS_KEY: [_group(100, 0.9)]}
    rng_a, rng_b = np.random.RandomState(3), np.random.RandomState(3)
    seq_a = _stream(params, rng_a)
    seq_b = _legacy_stream(params, rng_b)
    assert seq_a == seq_b
    assert rng_a.random_sample() == rng_b.random_sample()


def test_flow_shares_hold_on_average():
    params = {GROUPS_KEY: [_group(70, 0.8), _group(30, 1.6)]}
    rng = np.random.RandomState(0)
    n = 10_000
    slow = sum(sample_flow_arrival(params, rng)[1] == 0.8 for _ in range(n))
    assert abs(slow / n - 0.70) < 4 * np.sqrt(0.21 / n)


def test_flow_mix_reaches_runner_end_to_end():
    scenario = load_scenario(str(FIXTURES / "corridor_simple.json"))
    scenario.max_simulation_time = 60
    area = scenario.start_areas["jps-distributions_0"]
    del area["initial"]
    area["arrivals"] = [{"start": 0, "end": 20, "number": 40}]
    area["profiles"] = [{"profile": "slow", "share": 70}, {"profile": "fast", "share": 30}]

    def profile(speed):
        return {
            "radius": {"distribution": "constant", "mean": 0.2},
            "desired_speed": {"distribution": "constant", "mean": speed},
        }

    scenario.raw["agent_profiles"] = {"slow": profile(0.8), "fast": profile(1.6)}
    speeds = set()
    with ScenarioRunner(scenario, seed=5) as runner:
        total = 0
        for _ in range(2000):
            runner.step()
            for agent in runner.simulation.agents():
                speeds.add(round(runner.simulation.agent(agent.id).state.desired_speed, 6))
            total = runner.result().total_agents
            if total >= 40:
                break
    assert total == 40
    assert speeds == {0.8, 1.6}
