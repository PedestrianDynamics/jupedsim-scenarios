"""The pre-movement sampler lives in the library and needs no app module."""

from __future__ import annotations

import copy

import numpy as np
import pytest
from format_helpers import read_valid
from test_engine_input import scenario_from

from jupedsim_scenarios import run_scenario
from jupedsim_scenarios.premovement import sample_premovement

# Drawn once with the web app's module: a=2.0, b=15.0, seed=7, five values.
REFERENCE = {
    "gamma": [
        25.023829384521555,
        20.058235435564608,
        17.18851797880041,
        26.182855741474476,
        16.628482935524357,
    ],
    "lognormal": [
        7.5266668947911475,
        652.7427251729968,
        0.12098752590024049,
        1.1665467439117411e-05,
        0.008066288807938363,
    ],
    "weibull": [
        1.9543977582525311,
        2.003321552660587,
        1.9261103793172085,
        1.985279928647687,
        1.8003734152237205,
    ],
    "uniform": [
        10.12624106586067,
        13.663779412604482,
        12.083913973187515,
        4.927693469877694,
        5.90216170384593,
    ],
}


def test_same_seed_same_times():
    first = sample_premovement("gamma", 2.0, 15.0, 5, 7)
    assert first == sample_premovement("gamma", 2.0, 15.0, 5, 7)


@pytest.mark.parametrize("name", ["gamma", "lognormal", "weibull", "uniform"])
def test_times_are_non_negative(name):
    assert min(sample_premovement(name, 2.0, 15.0, 200, 1)) >= 0.0


def test_unknown_distribution():
    with pytest.raises(ValueError, match="premovement distribution"):
        sample_premovement("cauchy", 1.0, 1.0, 1, 1)


@pytest.mark.parametrize("name", sorted(REFERENCE))
def test_times_match_the_app_sampler(name):
    times = sample_premovement(name, 2.0, 15.0, 5, 7)
    assert times == pytest.approx(REFERENCE[name])


def corridor_with_premovement(**premovement):
    data = copy.deepcopy(read_valid("waiting_corridor"))
    data["start_areas"]["hall"]["premovement"] = premovement
    return scenario_from(data)


def test_run_with_premovement_needs_no_app_module():
    pytest.importorskip("jupedsim")
    scenario = corridor_with_premovement(distribution="gamma", a=2.0, b=5.0)
    result = run_scenario(scenario, seed=1)
    try:
        assert result.success
        assert result.total_agents == 10
    finally:
        result.cleanup()


def test_agents_stay_put_until_their_premovement_time():
    pytest.importorskip("jupedsim")
    scenario = corridor_with_premovement(distribution="uniform", a=10.0, b=12.0)
    result = run_scenario(scenario, seed=1)
    try:
        df = result.trajectory_dataframe()
        for _, agent in df.groupby("id"):
            moved = np.hypot(agent["x"] - agent["x"].iloc[0], agent["y"] - agent["y"].iloc[0])
            first_frame = agent["frame"].to_numpy()[(moved > 0.3).to_numpy()][0]
            assert first_frame / result.frame_rate >= 10.0
    finally:
        result.cleanup()
