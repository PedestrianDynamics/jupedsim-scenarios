"""One scenario and one seed give one run, also inside one process.

JuPedSim numbers agents per process, so a second run in the same process
gets other agent ids. Trajectories are compared with each id replaced by
its rank, which is the agent's creation order.
"""

from __future__ import annotations

import numpy as np
import pytest
from format_helpers import read_valid

from jupedsim_scenarios import Scenario, run_scenario, run_sweep


def _two_windows_with_initial() -> Scenario:
    data = read_valid("two_windows")
    data["start_areas"]["source"]["initial"] = {"number": 3}
    return Scenario(raw=data)


def _routed_corridor_with_arrivals() -> Scenario:
    data = read_valid("waiting_corridor")
    data["start_areas"]["hall"]["arrivals"] = [
        {"start": 0, "end": 10, "number": 8},
        {"start": 30, "end": 34, "number": 4},
    ]
    return Scenario(raw=data)


def _ranked(df) -> np.ndarray:
    """Trajectory rows with agent ids replaced by their creation rank."""
    ranks = {agent: rank for rank, agent in enumerate(sorted(df["id"].unique()))}
    ranked = df.assign(id=df["id"].map(ranks)).sort_values(["frame", "id"])
    return ranked[["frame", "id", "x", "y"]].to_numpy()


def _trajectory(result) -> np.ndarray:
    try:
        return _ranked(result.trajectory_dataframe())
    finally:
        result.cleanup()


@pytest.mark.parametrize(
    "build", [_two_windows_with_initial, _routed_corridor_with_arrivals], ids=["unrouted", "routed"]
)
def test_second_run_in_one_process_repeats_the_first(build):
    first = _trajectory(run_scenario(build(), seed=1))
    second = _trajectory(run_scenario(build(), seed=1))
    assert first.shape == second.shape
    np.testing.assert_array_equal(first, second)


def test_sweep_of_one_seed_twice_gives_two_equal_trials():
    sweep = run_sweep(_two_windows_with_initial(), seeds=[1, 1], workers=1)
    try:
        first, second = (_ranked(t.result.trajectory_dataframe()) for t in sweep.trials)
    finally:
        sweep.cleanup()
    assert first.shape == second.shape
    np.testing.assert_array_equal(first, second)
