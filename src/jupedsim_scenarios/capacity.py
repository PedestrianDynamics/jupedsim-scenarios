"""Start-area capacity rule shared with the web app.

The app refuses to place more agents in a start area than the area can
hold; the library applies the same rule before scaling a scenario so a
count that would silently turn into deferred spawns is rejected up front.

    max_agents = floor(walkable_area / (pi * radius**2) * PRACTICAL_PACKING_FACTOR)

``walkable_area`` is the part of the start area polygon that lies in its
region, without the region's holes, in square metres. ``radius`` is the
largest effective mean radius over the start area's profiles; without
profiles it is ``model.agent_defaults.radius`` (default 0.2 m). Both are
the values the run places the agents with.

This module is the single owner of :data:`PRACTICAL_PACKING_FACTOR`. The
frontend (``DistributionEditorModal.js``) mirrors the constant and points
back here; change both together.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from .agents import _sampling_params
from .geometry import area_of
from .simulation_init import _get_max_agent_radius

if TYPE_CHECKING:
    from .runner import Scenario

PRACTICAL_PACKING_FACTOR = 0.5
DEFAULT_AGENT_RADIUS = 0.2


def _start_area(scenario: Scenario, start_area_id: str) -> dict:
    """The v3 entry of the start area ``start_area_id``."""
    if start_area_id not in scenario.start_areas:
        raise KeyError(
            f"Start area {start_area_id!r} not found. Available: {list(scenario.start_areas)}"
        )
    return scenario.start_areas[start_area_id]


def start_area_walkable_area(scenario: Scenario, start_area_id: str) -> float:
    """Area in square metres of the start area within its region, holes excluded."""
    area = _start_area(scenario, start_area_id)
    return area_of(scenario.raw, area["region"], area["boundary"])


def max_agents_for_start_area(scenario: Scenario, start_area_id: str) -> int:
    """Largest agent count the start area ``start_area_id`` accepts under the app's rule."""
    params = _sampling_params(scenario.raw, start_area_id, _start_area(scenario, start_area_id))
    radius = float(_get_max_agent_radius(params) or DEFAULT_AGENT_RADIUS)
    area = start_area_walkable_area(scenario, start_area_id)
    theoretical = area / (math.pi * radius * radius)
    return max(0, math.floor(theoretical * PRACTICAL_PACKING_FACTOR))
