"""Positions for the agents of a start area.

A start area cut by holes or by its region's edge can fall apart into
several pieces; agents are spread over every piece that can hold one.
"""

from __future__ import annotations

import random

import jupedsim as jps


def _spawn_area_polygons(geometry):
    """Flatten a spawn geometry into its polygon components."""
    if geometry is None or geometry.is_empty:
        return []
    if geometry.geom_type == "Polygon":
        return [geometry]
    if geometry.geom_type == "MultiPolygon":
        return [poly for poly in getattr(geometry, "geoms", []) if not poly.is_empty]
    if geometry.geom_type == "GeometryCollection":
        polygons = []
        for geom in getattr(geometry, "geoms", []):
            polygons.extend(_spawn_area_polygons(geom))
        return polygons
    return []


def _placeable_spawn_polygons(geometry, distance_to_polygon):
    """Spawn polygons that can hold at least one agent.

    Why: a start area that crosses an obstacle by a few centimetres leaves
    slivers on the far side, and jupedsim raises on any piece where no point
    keeps ``distance_to_polygon`` from the boundary, failing the whole run.
    """
    return [
        polygon
        for polygon in _spawn_area_polygons(geometry)
        if not polygon.buffer(-distance_to_polygon).is_empty
    ]


def _no_placeable_piece_error(distance_to_polygon):
    return ValueError(
        "No part of the spawn area is wide enough for one agent of radius "
        f"{distance_to_polygon:.2f} m once obstacles are cut out. Enlarge the "
        "start area or move it away from the obstacle."
    )


def _distribute_positions_until_filled(spawn_area, distance_to_agents, distance_to_polygon, seed):
    """Return shuffled candidate positions across all connected spawn polygons.

    Pieces where jupedsim cannot sample a first point are skipped. Raises
    ``ValueError`` when the spawn area is not empty but no piece holds an agent.
    """
    pieces = _spawn_area_polygons(spawn_area)
    if not pieces:
        return []

    positions = []
    for index, polygon in enumerate(_placeable_spawn_polygons(spawn_area, distance_to_polygon)):
        try:
            positions.extend(
                jps.distribute_until_filled(
                    polygon=polygon,
                    distance_to_agents=distance_to_agents,
                    distance_to_polygon=distance_to_polygon,
                    seed=seed + index,
                )
            )
        except jps.distributions.IncorrectParameterError:
            # Why: erosion can leave a strip so thin that jupedsim's random
            # sampling never hits it; such a piece holds no agent.
            continue
    if not positions:
        raise _no_placeable_piece_error(distance_to_polygon)

    shuffle_rng = random.Random(seed)
    shuffle_rng.shuffle(positions)
    return positions


def _distribute_positions_by_number(
    spawn_area, number_of_agents, distance_to_agents, distance_to_polygon, seed
):
    """Place a fixed number of agents across all connected spawn polygons."""
    if number_of_agents <= 0 or not _spawn_area_polygons(spawn_area):
        return []
    polygons = _placeable_spawn_polygons(spawn_area, distance_to_polygon)
    if not polygons:
        raise _no_placeable_piece_error(distance_to_polygon)

    if len(polygons) == 1:
        return jps.distribute_by_number(
            polygon=polygons[0],
            number_of_agents=number_of_agents,
            distance_to_agents=distance_to_agents,
            distance_to_polygon=distance_to_polygon,
            seed=seed,
        )

    candidate_positions = _distribute_positions_until_filled(
        spawn_area=spawn_area,
        distance_to_agents=distance_to_agents,
        distance_to_polygon=distance_to_polygon,
        seed=seed,
    )
    if number_of_agents > len(candidate_positions):
        raise ValueError(
            f"Requested {number_of_agents} agents but only {len(candidate_positions)} positions fit in the connected spawn regions."
        )
    return candidate_positions[:number_of_agents]
