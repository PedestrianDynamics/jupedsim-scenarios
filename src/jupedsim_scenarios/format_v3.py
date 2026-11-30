"""Validator for scenario files of format version 3.

The JSON Schema in ``schema/scenario-v3.json`` is the written contract. This
module enforces the same structural rules in plain Python, plus the rules a
schema cannot express: id namespaces, references and geometry. Errors are
reported by path, for example ``start_areas.office.initial.number``.
"""

from __future__ import annotations

import math
import numbers
from typing import Any

import numpy as np
from shapely.geometry import Polygon

FORMAT_VERSION = 3
# numpy's legacy RandomState takes seeds below 2**32; the engine adds
# offsets below 2**31 to the scenario seed.
MAX_SEED = 2**31 - 1

MODEL_TYPES = (
    "CollisionFreeSpeedModelTordeux2016",
    "CollisionFreeSpeedModel",
    "MotivationCollisionFreeSpeedModel",
    "GeneralizedCentrifugalForceModel",
    "SocialForceModel",
    "AnticipationVelocityModel",
    "WarpDriverModel",
)
SAMPLED_DISTRIBUTIONS = ("constant", "gaussian")
# Per-agent fields whose value, or a profile's mean, must be above 0.
POSITIVE_AGENT_FIELDS = ("radius", "desired_speed")
PREMOVEMENT_DISTRIBUTIONS = ("gamma", "lognormal", "weibull", "uniform")
# Range of the pre-movement parameters each family needs; uniform also
# needs a <= b.
_PREMOVEMENT_RANGES: dict[str, dict[str, dict[str, float]]] = {
    "gamma": {"a": {"above": 0}, "b": {"above": 0}},
    "lognormal": {"b": {"minimum": 0}},
    "weibull": {"a": {"above": 0}, "b": {"above": 0}},
    "uniform": {"a": {"minimum": 0}},
}
# Top-level keys that only files of the pre-v3 format carry.
OLD_FORMAT_KEYS = ("distributions", "journeys_v2", "journeys", "checkpoints")

TOP_KEYS = (
    "format_version",
    "geometry",
    "simulation",
    "model",
    "agent_profiles",
    "exits",
    "waypoints",
    "zones",
    "start_areas",
    "routes",
    "editor",
)


class ScenarioFormatError(ValueError):
    """A scenario document breaks the format; ``path`` says where."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path


# --- helpers ---------------------------------------------------------------


def _join(base: str, key: str) -> str:
    return f"{base}.{key}" if base else key


def _fail(path: str, message: str) -> ScenarioFormatError:
    return ScenarioFormatError(path, message)


def _is_number(value: Any) -> bool:
    """A finite real number, numpy scalars included, never a boolean."""
    return (
        isinstance(value, numbers.Real)
        and not isinstance(value, (bool, np.bool_))
        and math.isfinite(value)
    )


def _is_integer(value: Any) -> bool:
    """An integer, numpy integers included, never a boolean."""
    return isinstance(value, numbers.Integral) and not isinstance(value, (bool, np.bool_))


def _object(value: Any, path: str) -> dict:
    if not isinstance(value, dict):
        raise _fail(path, "must be an object")
    return value


def _array(value: Any, path: str, min_items: int = 0) -> list:
    if not isinstance(value, list):
        raise _fail(path, "must be an array")
    if len(value) < min_items:
        raise _fail(path, f"must have at least {min_items} item(s)")
    return value


def _string(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value:
        raise _fail(path, "must be a non-empty string")
    return value


def _number(
    value: Any, path: str, *, minimum: float | None = None, above: float | None = None
) -> float:
    if not _is_number(value):
        raise _fail(path, "must be a number")
    if minimum is not None and value < minimum:
        raise _fail(path, f"must be at least {minimum}")
    if above is not None and value <= above:
        raise _fail(path, "must be positive" if above == 0 else f"must be greater than {above}")
    return value


def _integer(value: Any, path: str, minimum: int, maximum: int | None = None) -> int:
    if not _is_integer(value):
        raise _fail(path, "must be an integer")
    if value < minimum:
        raise _fail(path, "must be positive" if minimum == 1 else f"must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise _fail(path, f"must be at most {maximum}")
    return value


def _keys(obj: dict, path: str, required: tuple, optional: tuple = ()) -> None:
    """Reject unknown keys first, then missing required ones."""
    for key in obj:
        if key not in required and key not in optional:
            raise _fail(_join(path, str(key)), "unknown key")
    for key in required:
        if key not in obj:
            raise _fail(_join(path, key), "is required")


def _entries(value: Any, path: str, min_items: int = 0) -> dict:
    obj = _object(value, path)
    if len(obj) < min_items:
        raise _fail(path, f"must have at least {min_items} entry")
    return obj


def _point(value: Any, path: str) -> None:
    items = _array(value, path)
    if len(items) != 2 or not all(_is_number(c) for c in items):
        raise _fail(path, "must be a point [x, y]")


def _polygon(value: Any, path: str) -> None:
    points = _array(value, path, 3)
    for i, point in enumerate(points):
        _point(point, f"{path}[{i}]")


def _edge(value: Any, path: str) -> None:
    points = _array(value, path)
    if len(points) != 2:
        raise _fail(path, "must have exactly 2 points")
    for i, point in enumerate(points):
        _point(point, f"{path}[{i}]")


def _number_map(value: Any, path: str) -> None:
    for key, item in _object(value, path).items():
        _number(item, _join(path, key))


def _item_path(base: str, item: Any, index: int) -> str:
    ident = item.get("id") if isinstance(item, dict) else None
    return f"{base}.{ident}" if isinstance(ident, str) and ident else f"{base}[{index}]"


def _distribution_name(obj: dict, path: str, allowed: tuple) -> None:
    name = _string(obj["distribution"], _join(path, "distribution"))
    if name not in allowed:
        raise _fail(_join(path, "distribution"), f"must be one of {', '.join(allowed)}")


# --- structure, one function per section -----------------------------------


def _check_geometry(value: Any, path: str) -> None:
    geometry = _object(value, path)
    _keys(geometry, path, ("regions",), ("connectors",))
    regions = _array(geometry["regions"], f"{path}.regions", 1)
    for i, region in enumerate(regions):
        _check_region(region, _item_path(f"{path}.regions", region, i))
    connectors = _array(geometry.get("connectors", []), f"{path}.connectors")
    for i, connector in enumerate(connectors):
        _check_connector(connector, _item_path(f"{path}.connectors", connector, i))


def _check_region(value: Any, path: str) -> None:
    region = _object(value, path)
    _keys(region, path, ("id", "height", "boundary"), ("name", "holes"))
    _string(region["id"], _join(path, "id"))
    if "name" in region and not isinstance(region["name"], str):
        raise _fail(_join(path, "name"), "must be a string")
    _number(region["height"], _join(path, "height"))
    _polygon(region["boundary"], _join(path, "boundary"))
    for i, hole in enumerate(_array(region.get("holes", []), _join(path, "holes"))):
        _polygon(hole, f"{path}.holes[{i}]")
    if not _region_polygon(region).is_valid:
        raise _fail(path, "boundary and holes must form a valid polygon")


def _check_connector(value: Any, path: str) -> None:
    connector = _object(value, path)
    _keys(connector, path, ("id", "from", "from_edge", "to", "to_edge"))
    for key in ("id", "from", "to"):
        _string(connector[key], _join(path, key))
    _edge(connector["from_edge"], _join(path, "from_edge"))
    _edge(connector["to_edge"], _join(path, "to_edge"))


def _check_simulation(value: Any, path: str) -> None:
    sim = _object(value, path)
    _keys(sim, path, ("seed", "dt", "max_time"))
    _integer(sim["seed"], _join(path, "seed"), 0, MAX_SEED)
    _number(sim["dt"], _join(path, "dt"), above=0)
    _number(sim["max_time"], _join(path, "max_time"), above=0)


def _check_model(value: Any, path: str) -> None:
    model = _object(value, path)
    _keys(model, path, ("type",), ("parameters", "agent_defaults"))
    if model["type"] not in MODEL_TYPES:
        raise _fail(_join(path, "type"), f"must be one of {', '.join(MODEL_TYPES)}")
    for key in ("parameters", "agent_defaults"):
        if key in model:
            _number_map(model[key], _join(path, key))
    defaults = model.get("agent_defaults", {})
    for field in POSITIVE_AGENT_FIELDS:
        if field in defaults:
            _number(defaults[field], _join(path, f"agent_defaults.{field}"), above=0)


def _check_distribution(value: Any, path: str, allowed: tuple, *, positive: bool = False) -> None:
    dist = _object(value, path)
    _keys(dist, path, ("distribution", "mean"), ("std",))
    _distribution_name(dist, path, allowed)
    _number(dist["mean"], _join(path, "mean"), above=0 if positive else None)
    if dist["distribution"] == "gaussian" and "std" not in dist:
        raise _fail(_join(path, "std"), "is required for a gaussian distribution")
    if "std" in dist:
        _number(dist["std"], _join(path, "std"), minimum=0)


def _check_profiles(value: Any, path: str) -> None:
    for name, profile in _entries(value, path).items():
        profile_path = _join(path, name)
        for field, dist in _object(profile, profile_path).items():
            positive = field in POSITIVE_AGENT_FIELDS
            _check_distribution(
                dist, _join(profile_path, field), SAMPLED_DISTRIBUTIONS, positive=positive
            )


def _check_waiting_time(value: Any, path: str) -> None:
    wait = _object(value, path)
    _keys(wait, path, ("distribution", "mean"), ("std",))
    _distribution_name(wait, path, SAMPLED_DISTRIBUTIONS)
    _number(wait["mean"], _join(path, "mean"), minimum=0)
    if "std" in wait:
        _number(wait["std"], _join(path, "std"), minimum=0)


def _check_areas(value: Any, path: str) -> None:
    for i, area in enumerate(_array(value, path, 1)):
        area_path = f"{path}[{i}]"
        _keys(_object(area, area_path), area_path, ("region", "boundary"))
        _string(area["region"], _join(area_path, "region"))
        _polygon(area["boundary"], _join(area_path, "boundary"))


def _check_target(value: Any, path: str, *, waits: bool) -> None:
    target = _object(value, path)
    _keys(
        target,
        path,
        ("areas",),
        ("max_throughput", "waiting_time") if waits else ("max_throughput",),
    )
    _check_areas(target["areas"], _join(path, "areas"))
    if "max_throughput" in target:
        _number(target["max_throughput"], _join(path, "max_throughput"), above=0)
    if "waiting_time" in target:
        _check_waiting_time(target["waiting_time"], _join(path, "waiting_time"))
    if "waiting_time" in target and "max_throughput" in target:
        raise _fail(path, "a waypoint has a waiting_time or a max_throughput, not both")


def _check_targets(exits: Any, waypoints: Any) -> None:
    for name, exit_ in _entries(exits, "exits").items():
        _check_target(exit_, _join("exits", name), waits=False)
    for name, waypoint in _entries(waypoints, "waypoints").items():
        _check_target(waypoint, _join("waypoints", name), waits=True)


def _check_zones(value: Any, path: str) -> None:
    for name, zone in _entries(value, path).items():
        zone_path = _join(path, name)
        _keys(_object(zone, zone_path), zone_path, ("region", "speed_factor"), ("boundary",))
        _string(zone["region"], _join(zone_path, "region"))
        _number(zone["speed_factor"], _join(zone_path, "speed_factor"), above=0)
        if "boundary" in zone:
            _polygon(zone["boundary"], _join(zone_path, "boundary"))


def _check_routes(value: Any, path: str) -> None:
    for name, route in _entries(value, path).items():
        route_path = _join(path, name)
        _keys(_object(route, route_path), route_path, ("targets",))
        targets = _array(route["targets"], _join(route_path, "targets"), 1)
        for i, target in enumerate(targets):
            _string(target, f"{route_path}.targets[{i}]")


def _check_initial(value: Any, path: str) -> None:
    initial = _object(value, path)
    if set(initial) == {"number"}:
        _integer(initial["number"], _join(path, "number"), 1)
    elif set(initial) == {"density"}:
        _number(initial["density"], _join(path, "density"), above=0)
    else:
        raise _fail(path, "must hold either number or density")


def _check_window(value: Any, path: str) -> None:
    window = _object(value, path)
    _keys(window, path, ("start", "end", "number"), ("strict",))
    _number(window["start"], _join(path, "start"), minimum=0)
    _number(window["end"], _join(path, "end"), minimum=0)
    _integer(window["number"], _join(path, "number"), 1)
    if "strict" in window and not isinstance(window["strict"], bool):
        raise _fail(_join(path, "strict"), "must be true or false")
    if window["end"] <= window["start"]:
        raise _fail(path, "end must be greater than start")


def check_arrivals(value: Any, path: str, max_time: float) -> None:
    windows = _array(value, path)
    for i, window in enumerate(windows):
        _check_window(window, f"{path}[{i}]")
        for j in range(i):
            if _overlap(windows[j], window):
                raise _fail(f"{path}[{i}]", f"overlaps window [{j}]")
        if window["start"] >= max_time:
            raise _fail(f"{path}[{i}]", f"starts at or after simulation.max_time ({max_time})")


def _overlap(first: dict, second: dict) -> bool:
    """Windows are half-open: [start, end)."""
    return first["start"] < second["end"] and second["start"] < first["end"]


def _check_premovement(value: Any, path: str) -> None:
    pre = _object(value, path)
    _keys(pre, path, ("distribution", "a", "b"), ("seed",))
    _distribution_name(pre, path, PREMOVEMENT_DISTRIBUTIONS)
    _number(pre["a"], _join(path, "a"))
    _number(pre["b"], _join(path, "b"))
    for key, bound in _PREMOVEMENT_RANGES[pre["distribution"]].items():
        _number(pre[key], _join(path, key), **bound)
    if pre["distribution"] == "uniform" and pre["a"] > pre["b"]:
        raise _fail(path, "a, the shortest time, must not exceed b, the longest")
    if pre.get("seed") is not None:
        _integer(pre["seed"], _join(path, "seed"), 0)


def _check_weighted(
    value: Any, path: str, key: str, weight_key: str, min_items: int = 0
) -> None:
    for i, item in enumerate(_array(value, path, min_items)):
        item_path = f"{path}[{i}]"
        _keys(_object(item, item_path), item_path, (key, weight_key))
        _string(item[key], _join(item_path, key))
        _number(item[weight_key], _join(item_path, weight_key), above=0)


def _check_start_area(value: Any, path: str, max_time: float) -> None:
    area = _object(value, path)
    optional = ("profiles", "initial", "arrivals", "premovement", "routes")
    _keys(area, path, ("region", "boundary"), optional)
    _string(area["region"], _join(path, "region"))
    _polygon(area["boundary"], _join(path, "boundary"))
    if "profiles" in area:
        _check_weighted(area["profiles"], _join(path, "profiles"), "profile", "share", 1)
    if "routes" in area:
        _check_weighted(area["routes"], _join(path, "routes"), "route", "weight")
    if "initial" in area:
        _check_initial(area["initial"], _join(path, "initial"))
    if "arrivals" in area:
        check_arrivals(area["arrivals"], _join(path, "arrivals"), max_time)
    if "premovement" in area:
        _check_premovement(area["premovement"], _join(path, "premovement"))
    if "initial" not in area and "arrivals" not in area:
        raise _fail(path, "needs initial or arrivals")


def _check_start_areas(value: Any, path: str, max_time: float) -> None:
    for name, area in _entries(value, path, 1).items():
        _check_start_area(area, _join(path, name), max_time)


def _check_structure(data: dict) -> None:
    required = ("format_version", "geometry", "simulation", "model", "start_areas")
    _keys(data, "", required, TOP_KEYS)
    _check_geometry(data["geometry"], "geometry")
    _check_simulation(data["simulation"], "simulation")
    _check_model(data["model"], "model")
    _check_profiles(data.get("agent_profiles", {}), "agent_profiles")
    _check_targets(data.get("exits", {}), data.get("waypoints", {}))
    _check_zones(data.get("zones", {}), "zones")
    _check_start_areas(data["start_areas"], "start_areas", data["simulation"]["max_time"])
    _check_routes(data.get("routes", {}), "routes")
    if not isinstance(data.get("editor", {}), dict):
        raise _fail("editor", "must be an object")


# --- ids, references and geometry ------------------------------------------


def _region_polygon(region: dict) -> Polygon:
    return Polygon(region["boundary"], region.get("holes", []))


def connector_polygon(connector: dict) -> Polygon:
    """Horizontal projection of a connector: the quadrilateral spanned by its two edges."""
    first, second = connector["from_edge"], connector["to_edge"]
    crossed = Polygon([*first, *reversed(second)])
    if crossed.is_valid:
        return crossed
    return Polygon([*first, *second])


def region_polygons(data: dict) -> dict[str, Polygon]:
    """Polygon of every region, and the projection of every connector, by id."""
    geometry = data["geometry"]
    polygons = {r["id"]: _region_polygon(r) for r in geometry["regions"]}
    for connector in geometry.get("connectors", []):
        polygons[connector["id"]] = connector_polygon(connector)
    return polygons


def _check_unique(ids: list[tuple[str, str]], what: str) -> None:
    seen: set[str] = set()
    for path, ident in ids:
        if ident in seen:
            raise _fail(path, f"{what} id '{ident}' is already used")
        seen.add(ident)


def _check_namespaces(data: dict) -> None:
    geometry = data["geometry"]
    regions = [(f"geometry.regions.{r['id']}", r["id"]) for r in geometry["regions"]]
    connectors = [
        (f"geometry.connectors.{c['id']}", c["id"]) for c in geometry.get("connectors", [])
    ]
    _check_unique(regions + connectors, "region")
    exits = [(f"exits.{k}", k) for k in data.get("exits", {})]
    waypoints = [(f"waypoints.{k}", k) for k in data.get("waypoints", {})]
    _check_unique(exits + waypoints, "target")


def _check_reference(ident: str, known: Any, path: str, what: str) -> None:
    if ident not in known:
        raise _fail(path, f"unknown {what} '{ident}'")


def _check_connections(data: dict, floors: dict) -> None:
    for connector in data["geometry"].get("connectors", []):
        path = f"geometry.connectors.{connector['id']}"
        for key in ("from", "to"):
            _check_reference(connector[key], floors, _join(path, key), "region")


def _check_inside(boundary: list, region_id: str, floors: dict, path: str) -> None:
    """Valid polygon without holes that overlaps its region or connector projection."""
    polygon = Polygon(boundary)
    if not polygon.is_valid or polygon.area == 0:
        raise _fail(path, "must be a valid polygon")
    floor = floors.get(region_id)
    if floor is not None and polygon.intersection(floor).area == 0:
        raise _fail(path, f"lies outside region '{region_id}'")


def _check_placed(item: dict, regions: set, floors: dict, path: str) -> None:
    """An area, start area or zone: a region reference and its boundary."""
    _check_reference(item["region"], regions, _join(path, "region"), "region")
    if "boundary" in item:
        _check_inside(item["boundary"], item["region"], floors, _join(path, "boundary"))


def _check_placements(data: dict, regions: set, floors: dict) -> None:
    for section in ("exits", "waypoints"):
        for name, target in data.get(section, {}).items():
            for i, area in enumerate(target["areas"]):
                _check_placed(area, regions, floors, f"{section}.{name}.areas[{i}]")
    for section in ("zones", "start_areas"):
        for name, item in data.get(section, {}).items():
            _check_placed(item, regions, floors, _join(section, name))


def _check_area_profiles(items: list, profiles: dict, path: str) -> None:
    """Each profile of a start area is known and listed once."""
    seen: dict[str, int] = {}
    for i, item in enumerate(items):
        name, item_path = item["profile"], f"{path}.profiles[{i}].profile"
        _check_reference(name, profiles, item_path, "profile")
        if name in seen:
            raise _fail(item_path, f"profile '{name}' is already listed at profiles[{seen[name]}]")
        seen[name] = i


def _check_start_area_references(data: dict) -> None:
    profiles, routes = data.get("agent_profiles", {}), data.get("routes", {})
    for name, area in data["start_areas"].items():
        path = _join("start_areas", name)
        _check_area_profiles(area.get("profiles", []), profiles, path)
        for i, item in enumerate(area.get("routes", [])):
            _check_reference(item["route"], routes, f"{path}.routes[{i}].route", "route")
        if "routes" not in area and not data.get("exits"):
            # Without routes an agent walks to the nearest exit.
            raise _fail(path, "needs routes in a scenario without exits")


def _check_route_targets(data: dict) -> None:
    exits = data.get("exits", {})
    targets = set(exits) | set(data.get("waypoints", {}))
    for name, route in data.get("routes", {}).items():
        last = len(route["targets"]) - 1
        for i, target in enumerate(route["targets"]):
            path = f"routes.{name}.targets[{i}]"
            _check_reference(target, targets, path, "target")
            if target in exits and i < last:
                raise _fail(path, f"an exit must be the last target of a route; '{target}' is not")


def _check_references(data: dict) -> None:
    geometry = data["geometry"]
    floors = {r["id"]: _region_polygon(r) for r in geometry["regions"]}
    projections = region_polygons(data)
    _check_connections(data, floors)
    _check_placements(data, set(projections), projections)
    _check_start_area_references(data)
    _check_route_targets(data)


# --- entry point -----------------------------------------------------------


def _check_version(data: dict) -> None:
    if "format_version" not in data and any(key in data for key in OLD_FORMAT_KEYS):
        raise _fail(
            "format_version",
            "this is the old scenario format; open it in the web app, which "
            f"converts it to format version {FORMAT_VERSION}",
        )
    if "format_version" in data and data["format_version"] != FORMAT_VERSION:
        raise _fail(
            "format_version",
            f"this library reads version {FORMAT_VERSION}, "
            f"the file says {data['format_version']!r}",
        )


def validate(data: dict) -> None:
    """Raise :class:`ScenarioFormatError` at the first rule the document breaks."""
    _object(data, "")
    _check_version(data)
    _check_structure(data)
    _check_namespaces(data)
    _check_references(data)
