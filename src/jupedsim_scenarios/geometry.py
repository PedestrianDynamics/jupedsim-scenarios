"""JuPedSim geometry built from a scenario format v3 document."""

from __future__ import annotations

from dataclasses import dataclass

import jupedsim as jps
from shapely.geometry import Polygon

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


def area_of(data: dict, region_id: str, boundary: list) -> float:
    """Walkable area in square metres of ``boundary`` within a region (holes excluded)."""
    return float(Polygon(boundary).intersection(region_polygons(data)[region_id]).area)
