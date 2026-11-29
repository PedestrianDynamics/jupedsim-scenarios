"""``Scenario.plot(show_routes=...)`` route overlay.

Routes are drawn as curved arrows from each start area that uses a route
through the centroids of the route's targets.
"""

from __future__ import annotations

import pytest

from jupedsim_scenarios import load_scenario, run_scenario

JOURNEY_SCENARIO = "examples/cookbook/scenario_files/stage-routing-square-room"
# Two start areas, each on its own route.
TWO_ROUTE_SCENARIO = "examples/assets/scenario.zip"


def _arrow_count(ax):
    from matplotlib.text import Annotation

    return sum(
        isinstance(t, Annotation) and t.arrow_patch is not None
        for t in ax.texts
    )


def test_plot_draws_journey_arrows():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")

    scenario = load_scenario(JOURNEY_SCENARIO)
    # One start area on one route of two targets -> two connecting arrows.
    assert len(scenario.routes) == 1
    ax = scenario.plot()
    assert _arrow_count(ax) == 2
    legend_labels = {t.get_text() for t in ax.get_legend().get_texts()}
    assert "Route" in legend_labels


def test_plot_draws_one_path_per_route_and_start_area():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")

    scenario = load_scenario(TWO_ROUTE_SCENARIO)
    assert len(scenario.routes) == 2
    assert f"Routes:        {len(scenario.routes)}" in scenario.summary()
    ax = scenario.plot()
    # start -> 2 targets and start -> 3 targets.
    assert _arrow_count(ax) == 5
    legend_labels = {t.get_text() for t in ax.get_legend().get_texts()}
    assert "Route" in legend_labels


def test_plot_show_journeys_false_draws_no_arrows():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")

    scenario = load_scenario(JOURNEY_SCENARIO)
    ax = scenario.plot(show_routes=False)
    assert _arrow_count(ax) == 0
    legend_labels = {t.get_text() for t in ax.get_legend().get_texts()}
    assert "Route" not in legend_labels


def test_plot_overlays_trajectories():
    pytest.importorskip("matplotlib").use("Agg")

    scenario = load_scenario(JOURNEY_SCENARIO)
    result = run_scenario(scenario, seed=42)
    try:
        ax_plain = scenario.plot()
        # Passing trajectories alone draws the overlay (no flag needed).
        ax_traj = scenario.plot(trajectories=result)
        assert len(ax_traj.get_lines()) > len(ax_plain.get_lines())
        # Explicit suppression wins even when data is given.
        ax_off = scenario.plot(trajectories=result, show_trajectories=False)
        assert len(ax_off.get_lines()) == len(ax_plain.get_lines())
    finally:
        result.cleanup()


def test_plot_reports_a_cleaned_up_result():
    pytest.importorskip("matplotlib").use("Agg")

    scenario = load_scenario(JOURNEY_SCENARIO)
    result = run_scenario(scenario, seed=42)
    result.cleanup()
    with pytest.raises(FileNotFoundError):
        scenario.plot(trajectories=result)


def test_plot_show_trajectories_requires_data():
    pytest.importorskip("matplotlib").use("Agg")

    scenario = load_scenario(JOURNEY_SCENARIO)
    with pytest.raises(ValueError):
        scenario.plot(show_trajectories=True)
