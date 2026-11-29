"""Placement-failure errors must reference the user's distribution id
(e.g. ``jps-distributions_0``), not an opaque enumerate index.

Pre-fix the error read::

    CRITICAL: Failed to place agents in distribution area 0. ...

Downstream tools (the Web editor labels its start areas "Start 1",
"Start 2", ...) could not map "distribution area 0" back to a specific
geometry — both because the index was zero-based against a one-based UI
*and* because it was the internal enumerate position rather than the
stable ``jps-distributions_N`` key. This test pins the dist_id in the
error so future refactors of the spawn loop can't silently regress to
the opaque index.
"""

from __future__ import annotations

import pathlib

import pytest

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture
def overcrowded_scenario():
    """Same geometry as the corridor fixture, but the start area is asked
    to hold ten thousand agents — guaranteed to fail at placement.

    We drop the routes so the dispatcher in
    ``initialize_simulation_from_json`` routes to
    ``_initialize_with_fallback`` (the legacy path whose error messages
    are the subject of this regression). The routed path
    (``_add_agents``) already reports ``dist_key`` correctly; keeping the
    routes would make this test pass vacuously without exercising the
    fixed code. ``test_scenario_v3`` checks the same message with a v3 id
    that differs from the engine's.
    """
    pytest.importorskip("jupedsim")
    from jupedsim_scenarios import load_scenario

    scenario = load_scenario(FIXTURES / "corridor_simple.json")
    area = scenario.start_areas["jps-distributions_0"]
    area["initial"]["number"] = 10000
    # Force the dispatcher down the fallback path:
    area.pop("routes")
    scenario.raw.pop("routes")
    return scenario


def test_placement_failure_names_the_distribution_id(overcrowded_scenario):
    from jupedsim_scenarios import run_scenario

    with pytest.raises(Exception) as exc_info:
        result = run_scenario(overcrowded_scenario, seed=42)
        result.cleanup()  # only reached if run somehow succeeded

    msg = str(exc_info.value)
    assert "jps-distributions_0" in msg, (
        "placement-failure error lost the distribution id; users can no "
        "longer trace the failure back to a specific start area. "
        f"Got: {msg!r}"
    )
    # Guard against future regressions where the id is added *and* the
    # opaque integer index is left behind unquoted.
    assert "distribution area 0" not in msg, (
        f"error still references opaque enumerate index. Got: {msg!r}"
    )
