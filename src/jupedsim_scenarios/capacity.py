"""Start-area capacity rule shared with the web app.

The app refuses to place more agents in a start area than the area can
hold; the library applies the same rule before scaling a scenario so a
count that would silently turn into deferred spawns is rejected up front.

    max_agents = floor(walkable_area / (pi * radius**2) * PRACTICAL_PACKING_FACTOR)

``walkable_area`` is the start area polygon minus the obstacles (the
holes of the walkable area), in square metres. ``radius`` is the largest
effective mean radius over the start area's profiles; without profiles
it is ``model.agent_defaults.radius`` (default 0.2 m). Both are read
from the engine input the scenario translates to, so the rule sees
what the run uses.

This module is the single owner of :data:`PRACTICAL_PACKING_FACTOR`. The
frontend (``DistributionEditorModal.js``) mirrors the constant and points
back here; change both together.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from shapely.geometry import Polygon
from shapely.ops import unary_union

from .engine_input import engine_ids, to_engine_input
from .population import GROUPS_KEY, MIX_KEY, resolve_groups
from .simulation_init import _get_max_agent_radius

if TYPE_CHECKING:
    from .runner import Scenario

PRACTICAL_PACKING_FACTOR = 0.5
DEFAULT_AGENT_RADIUS = 0.2


def _engine_area(scenario: Scenario, start_area_id: str) -> tuple[dict, dict]:
    """The engine input and the engine entry of the start area ``start_area_id``."""
    if start_area_id not in scenario.start_areas:
        raise KeyError(
            f"Start area {start_area_id!r} not found. Available: {list(scenario.start_areas)}"
        )
    engine, _ = to_engine_input(scenario.raw)
    engine_id = engine_ids(scenario.raw)["start_areas", start_area_id]
    return engine, engine["distributions"][engine_id]


def start_area_walkable_area(scenario: Scenario, start_area_id: str) -> float:
    """Area in square metres of the start area polygon minus obstacles."""
    _, dist = _engine_area(scenario, start_area_id)
    polygon = Polygon(dist.get("coordinates", []))
    if polygon.is_empty:
        return 0.0
    holes = [Polygon(interior) for interior in scenario.walkable_polygon.interiors]
    if not holes:
        return float(polygon.area)
    return float(polygon.difference(unary_union(holes)).area)


def max_agents_for_start_area(scenario: Scenario, start_area_id: str) -> int:
    """Largest agent count the start area ``start_area_id`` accepts under the app's rule."""
    engine, dist = _engine_area(scenario, start_area_id)
    params = dist.get("parameters", {})
    mix = params.get(MIX_KEY)
    if mix:
        groups = resolve_groups(mix, engine.get("population_profiles") or {})
        radius = _get_max_agent_radius({GROUPS_KEY: groups})
    else:
        radius = float(params.get("radius", DEFAULT_AGENT_RADIUS) or DEFAULT_AGENT_RADIUS)
    area = start_area_walkable_area(scenario, start_area_id)
    theoretical = area / (math.pi * radius * radius)
    return max(0, math.floor(theoretical * PRACTICAL_PACKING_FACTOR))
