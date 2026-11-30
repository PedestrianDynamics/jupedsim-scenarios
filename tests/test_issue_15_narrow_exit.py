"""Regression test for issue #15.

An agent must leave through a narrow exit (5 cm wide here) instead of
stalling a few centimetres short of it until `max_simulation_time`.
"""

from __future__ import annotations

import pathlib

import pytest

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture
def narrow_exit_scenario():
    pytest.importorskip("jupedsim")
    from jupedsim_scenarios import load_scenario

    return load_scenario(FIXTURES / "issue_15_narrow_exit.json")


def test_narrow_exit_agent_despawns(narrow_exit_scenario):
    """Single agent through a 5cm-wide exit must evacuate well before
    `max_simulation_time = 60s`. Pre-fix this hit the cap at 60.0s."""
    from jupedsim_scenarios import run_scenario

    result = run_scenario(narrow_exit_scenario, seed=42)
    try:
        assert result.success, result.metrics.get("message")
        assert result.metrics["agents_evacuated"] == 1, (
            f"expected the single agent to evacuate; "
            f"metrics={result.metrics}"
        )
        assert result.evacuation_time < 30.0, (
            f"evacuation_time={result.evacuation_time:.2f}s suggests the "
            "despawn never fired (pre-fix this pinned at max_simulation_time=60s)"
        )
    finally:
        result.cleanup()
