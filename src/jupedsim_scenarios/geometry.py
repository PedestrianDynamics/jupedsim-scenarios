"""JuPedSim geometry built from a scenario format v3 document."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import jupedsim as jps
import numpy as np
import shapely
from shapely.geometry import Polygon
from shapely.ops import unary_union

from .format_v3 import ScenarioFormatError, region_polygons


@dataclass(frozen=True)
class BuiltGeometry:
    """A built JuPedSim geometry and the mapping to the document's region ids."""

    geometry: jps.Geometry
    regions: dict[str, jps.Region]
    region_ids: dict[int, str]
    polygons: dict[str, Polygon]

    def polygon(self, region_id: str) -> Polygon:
        """Polygon of a region with its holes; for a connector, its horizontal projection."""
        return self.polygons[region_id]


def _edge(points: list) -> tuple[tuple[float, float], tuple[float, float]]:
    first, second = points
    return (first[0], first[1]), (second[0], second[1])


def _add_regions(builder: jps.GeometryBuilder, regions: list[dict]) -> dict[str, jps.Region]:
    handles = {}
    for region in regions:
        try:
            handles[region["id"]] = builder.add_region(
                boundary=[(x, y) for x, y in region["boundary"]],
                holes=[[(x, y) for x, y in hole] for hole in region.get("holes", [])],
                height=region["height"],
                name=region["id"],
            )
        except jps.SimulationError as error:
            raise ScenarioFormatError(f"geometry.regions.{region['id']}", str(error)) from error
    return handles


def _add_connectors(
    builder: jps.GeometryBuilder, connectors: list[dict], handles: dict[str, jps.Region]
) -> list[str]:
    for connector in connectors:
        try:
            builder.connect_regions(
                from_region=handles[connector["from"]],
                from_edge=_edge(connector["from_edge"]),
                to_region=handles[connector["to"]],
                to_edge=_edge(connector["to_edge"]),
                name=connector["id"],
            )
        except jps.SimulationError as error:
            raise ScenarioFormatError(
                f"geometry.connectors.{connector['id']}", str(error)
            ) from error
    return [connector["id"] for connector in connectors]


def build_geometry(data: dict) -> BuiltGeometry:
    """Build the regions and connectors of a validated v3 document."""
    spec = data["geometry"]
    builder = jps.GeometryBuilder()
    handles = _add_regions(builder, spec["regions"])
    connector_ids = _add_connectors(builder, spec.get("connectors", []), handles)
    try:
        geometry = builder.build()
    except jps.SimulationError as error:
        raise ScenarioFormatError("geometry", str(error)) from error
    regions = {name: geometry.region(name) for name in [*handles, *connector_ids]}
    return BuiltGeometry(
        geometry=geometry,
        regions=regions,
        region_ids={region.id: name for name, region in regions.items()},
        polygons=region_polygons(data),
    )


def region_heights(data: dict, region_ids: dict[int, str]) -> dict[int, Any]:
    """What :func:`heights_at` needs, per JuPedSim region id.

    A region maps to its height; a connector to ``{"from_edge", "to_edge",
    "heights"}``: its two edges and the heights of the regions they join.
    Plain floats and lists only, so the mapping survives a JSON round trip.
    """
    spec = data["geometry"]
    floors = {region["id"]: float(region["height"]) for region in spec["regions"]}
    connectors = {
        connector["id"]: {
            "from_edge": [list(point) for point in connector["from_edge"]],
            "to_edge": [list(point) for point in connector["to_edge"]],
            "heights": [floors[connector["from"]], floors[connector["to"]]],
        }
        for connector in spec.get("connectors", [])
    }
    return {jps_id: floors.get(name, connectors.get(name)) for jps_id, name in region_ids.items()}


def connector_heights(x, y, connector: dict) -> np.ndarray:
    """Height at the points ``(x, y)`` of a connector, linear between its edges.

    JuPedSim only accepts connectors with parallel edges; ``t`` is the
    distance of a point from the line of ``from_edge`` divided by the
    distance between the two edge lines, clipped to [0, 1]. On our staircase
    example and on a sheared variant of it this matches JuPedSim's own
    stored ``z`` within 3e-7 m (the precision of the file's float32).
    """
    start, end = (np.asarray(point, dtype=float) for point in connector["from_edge"])
    normal = np.array([start[1] - end[1], end[0] - start[0]])
    span = (np.asarray(connector["to_edge"][0], dtype=float) - start) @ normal
    points = np.column_stack([np.asarray(x, dtype=float), np.asarray(y, dtype=float)])
    t = np.clip(((points - start) @ normal) / span, 0.0, 1.0)
    low, high = connector["heights"]
    return low + (high - low) * t


def heights_at(x, y, region, heights: dict[int, Any]) -> np.ndarray:
    """Height of each point ``(x, y)`` in JuPedSim region ``region``, from
    :func:`region_heights`: a floor's height, or on a connector
    :func:`connector_heights`."""
    x, y, region = np.asarray(x), np.asarray(y), np.asarray(region)
    z = np.empty(len(region), dtype=float)
    for region_id in np.unique(region).tolist():
        rows = region == region_id
        spec = heights[int(region_id)]
        z[rows] = connector_heights(x[rows], y[rows], spec) if isinstance(spec, dict) else spec
    return z


def area_of(data: dict, region_id: str, boundary: list) -> float:
    """Walkable area in square metres of ``boundary`` within a region (holes excluded)."""
    return float(Polygon(boundary).intersection(region_polygons(data)[region_id]).area)


def target_area_boundaries(
    boundary: list, region: Polygon, standoff: float, cell: float
) -> list[list]:
    """The areas JuPedSim gets for one target area in ``region``.

    JuPedSim counts an agent as arrived when it stands in a floor-field cell
    of edge ``cell`` whose centre lies in the area; an agent keeps
    ``standoff`` from the walls. An area is handed over unchanged if its part
    in the region is at least ``standoff + cell / 2`` deep, or if such a
    cell lies where an agent can stand on any lattice. A thinner one is
    swept by that depth both ways along its thin direction, each slice of
    it only as far as the first wall, so every point it gains lies on a
    straight walkable line from the area along that direction.
    """
    if not too_thin(boundary, region, standoff, cell):
        return [boundary]
    walkable = Polygon(boundary).intersection(region)
    grown = _thicken(walkable, region, standoff + cell / 2)
    return [[list(point) for point in piece.exterior.coords[:-1]] for piece in _polygons(grown)]


def too_thin(boundary: list, region: Polygon, standoff: float, cell: float) -> bool:
    """True if JuPedSim gets a target area widened: its part in ``region`` is
    less than ``standoff + cell / 2`` deep and no floor-field cell centred in
    it lies where an agent can stand (see :func:`target_area_boundaries`)."""
    depth = standoff + cell / 2
    walkable = Polygon(boundary).intersection(region)
    if walkable.is_empty or not walkable.buffer(-depth / 2).is_empty:
        return False
    return not _reachable(walkable, region, standoff, cell)


def _reachable(walkable, region: Polygon, standoff: float, cell: float) -> bool:
    """True if a cell centred in ``walkable`` reaches where an agent can stand,
    wherever the lattice lies: a disc holding a lattice point fits there."""
    centres = walkable.intersection(region.buffer(-(standoff - cell / 2)))
    return not centres.buffer(-cell * math.sqrt(2) / 2).is_empty


def _thicken(shape, region: Polygon, depth: float):
    """``shape`` swept by ``depth`` across the short side of its bounding
    rectangle; also along the long side if that is shorter than ``depth``."""
    # Shapely flags a division by zero for axis-parallel sides; the rectangle is right.
    with np.errstate(divide="ignore", invalid="ignore"):
        rectangle = shape.minimum_rotated_rectangle
    a, b, c, _ = (np.array(point) for point in rectangle.exterior.coords[:4])
    if np.linalg.norm(b - a) < np.linalg.norm(c - b):
        a, b, c = b, c, c + (a - b)
    along = (b - a) / np.linalg.norm(b - a)
    across = (c - b) / np.linalg.norm(c - b)
    grown = _sweep(shape, region, along, across, depth)
    if np.linalg.norm(b - a) >= depth:
        return grown
    return _sweep(grown, region, across, along, depth)


# Width of the slices a thin area is swept in; a slice may pass a wall's
# end by at most this much.
_SLICE = 0.02


def _sweep(shape, region: Polygon, along, across, depth: float):
    """``shape`` swept ``depth`` both ways along ``across`` in slices along
    ``along``, each slice kept only where it is connected to ``shape``
    inside the walkable ``region``."""
    lo, hi = _extent(shape, along)
    parts = [shape]
    for start in np.arange(lo, hi, _SLICE):
        parts.extend(
            _sweep_slice(shape, region, along, across, depth, start, min(start + _SLICE, hi))
        )
    return unary_union(parts)


def _sweep_slice(shape, region: Polygon, along, across, depth: float, start, end) -> list:
    slice_ = shape.intersection(_box(along, across, (start, end), _extent(shape, across)))
    if slice_.is_empty:
        return []
    low, high = _extent(slice_, across)
    reach = _box(along, across, (start, end), (low - depth, high + depth))
    return [part for part in _polygons(region.intersection(reach)) if part.intersects(slice_)]


def _extent(shape, direction) -> tuple[float, float]:
    """Smallest and largest coordinate of ``shape`` along the unit ``direction``."""
    values = shapely.get_coordinates(shape) @ direction
    return float(values.min()), float(values.max())


def _box(along, across, span_along, span_across) -> Polygon:
    """The rectangle of the given spans along two orthogonal unit directions."""
    (s0, s1), (t0, t1) = span_along, span_across
    return Polygon([s * along + t * across for s, t in ((s0, t0), (s1, t0), (s1, t1), (s0, t1))])


def _polygons(shape) -> list[Polygon]:
    parts = getattr(shape, "geoms", [shape])
    return [part for part in parts if isinstance(part, Polygon) and not part.is_empty]
