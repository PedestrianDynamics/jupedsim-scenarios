"""``ScenarioResult.visualise()`` — interactive plotly playback of a run.

Builds a plotly Figure with one animation frame per trajectory frame, a play
button, and a time slider; optionally writes a self-contained HTML file.
"""

from __future__ import annotations

import pytest

from jupedsim_scenarios import run_scenario


def test_visualise_returns_figure_with_frames(corridor_scenario):
    go = pytest.importorskip("plotly.graph_objects")
    from jupedsim_scenarios.runner import _TARGET_ANIMATION_FRAMES

    result = run_scenario(corridor_scenario, seed=42)
    try:
        fig = result.visualise(every_nth_frame=5)
        assert isinstance(fig, go.Figure)
        # Animation frames plus a slider and play/pause controls.
        assert len(fig.frames) > 0
        assert fig.layout.sliders
        assert fig.layout.updatemenus
        # Auto stride keeps the frame count near the target cap.
        auto = result.visualise()
        assert len(auto.frames) <= _TARGET_ANIMATION_FRAMES
    finally:
        result.cleanup()


def test_visualise_rejects_bad_every_nth_frame(corridor_scenario):
    pytest.importorskip("plotly.graph_objects")

    result = run_scenario(corridor_scenario, seed=42)
    try:
        with pytest.raises(ValueError):
            result.visualise(every_nth_frame=0)
    finally:
        result.cleanup()


def test_visualise_saves_html(corridor_scenario, tmp_path):
    pytest.importorskip("plotly.graph_objects")

    result = run_scenario(corridor_scenario, seed=42)
    try:
        out = tmp_path / "run.html"
        result.visualise(save_path=out, every_nth_frame=5)
        assert out.exists()
        assert out.stat().st_size > 0
    finally:
        result.cleanup()


def test_visualise_raises_without_sqlite(corridor_scenario):
    pytest.importorskip("plotly.graph_objects")

    result = run_scenario(corridor_scenario, seed=42)
    result.cleanup()  # deletes the sqlite file
    with pytest.raises(FileNotFoundError):
        result.visualise()


def test_visualise_shows_run_local_agent_ids(corridor_scenario):
    """JuPedSim numbers agents across runs of a process; the playback shows
    the ids of the trajectory table, 1..N for this run."""
    pytest.importorskip("plotly.graph_objects")
    import re

    run_scenario(corridor_scenario, seed=1).cleanup()
    result = run_scenario(corridor_scenario, seed=42)
    try:
        assert min(result.agent_ids) > result.total_agents  # JuPedSim's ids are not 1..N here
        fig = result.visualise(every_nth_frame=5)
        texts = [t for frame in fig.frames for trace in frame.data for t in (trace.text or ())]
        shown = {int(m) for t in texts for m in re.findall(r"ID: (\d+)", str(t))}
        assert shown
        assert shown <= set(range(1, result.total_agents + 1))
    finally:
        result.cleanup()
