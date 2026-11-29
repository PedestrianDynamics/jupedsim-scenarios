"""Convert a scenario of the old format into a scenario format v3 document.

    python scripts/convert_legacy_scenario.py <input dir|zip|json> <output scenario.json>

The input is a directory with one ``*.json`` and one ``*.wkt``, a zip of the
two, or a JSON file that embeds ``walkable_area_wkt``. The script writes the
v3 file and prints one note for everything it could not carry over
faithfully. ``convert(old, walkable_wkt)`` does the same in Python.

The rules follow the spec's "What the app's importer must preserve". Values
are read the way the engine reads them, so the converted file runs as the
old one did. Old ids are kept as v3 ids; each section is written in the
order that gives every element its old engine id, because the engine seeds
random streams from these ids. This is a development tool, not part of the
package.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import zipfile
from typing import Any

import shapely
from shapely import wkt as shapely_wkt
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from jupedsim_scenarios.agent_parameters import OVERRIDES_KEY, PER_AGENT_FIELDS
from jupedsim_scenarios.engine_input import _MODEL_LEVEL_KEYS, ENGINE_MODEL_NAMES, engine_ids
from jupedsim_scenarios.population import GROUPS_KEY, resolve_groups
from jupedsim_scenarios.premovement import _PRESETS
from jupedsim_scenarios.simulation_init import (
    _checkpoint_carries_behavior,
    _estimate_max_capacity,
    _fallback_spawn_area,
    _find_nearest_exit,
    _flow_windows,
    _get_distribution_mode_and_count,
    _get_distribution_percentage,
    _get_max_agent_radius,
    _normalize_bool,
    _normalize_checkpoint_mode,
    _normalize_speed_factor,
    _speed_param,
    uses_complete_config,
)

V3_MODEL_NAMES = {engine: v3 for v3, engine in ENGINE_MODEL_NAMES.items()}
# Values the old loader and JuPedSim use when the file leaves them out.
LOADER_DEFAULTS = {"seed": 42, "dt": 0.01, "max_time": 300}
SEED_SECTIONS = {
    "start_areas": "jps-distributions_",
    "exits": "jps-exits_",
    "waypoints": "jps-checkpoints_",
    "zones": "jps-zones_",
}
GRID = 20  # sample points per side for the nearest-exit split


class _Context:
    """The old file and what every section needs from it."""

    def __init__(self, old: dict, walkable_wkt: str) -> None:
        self.old = old
        self.walkable = shapely_wkt.loads(walkable_wkt)
        self.regions = _region_polygons(self.walkable)
        self.complete = uses_complete_config(old)
        self.sim_params = (
            old.get("config", {}).get("simulation_settings", {}).get("simulationParams", {})
        )
        self.engine_type = self.sim_params.get("model_type") or old.get(
            "model_type", "CollisionFreeSpeedModel"
        )
        self.notes: list[str] = []
        self.editor: dict[str, Any] = {}
        self.extra_zones: dict[str, dict] = {}

    def note(self, text: str) -> None:
        self.notes.append(text)


# --- reading ---------------------------------------------------------------


def read_old_file(path: str | pathlib.Path) -> tuple[dict, str]:
    """The old dictionary and walkable WKT of a directory, zip or self-contained JSON."""
    path = pathlib.Path(path)
    if path.is_dir():
        json_path = _only(path, sorted(p.name for p in path.glob("*.json")), ".json")
        wkt_path = _only(path, sorted(p.name for p in path.glob("*.wkt")), ".wkt")
        return json.loads((path / json_path).read_text()), (path / wkt_path).read_text().strip()
    if path.suffix == ".json":
        data = json.loads(path.read_text())
        if not data.get("walkable_area_wkt"):
            raise ValueError(f"{path}: the JSON file embeds no walkable_area_wkt")
        return data, data["walkable_area_wkt"].strip()
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        json_name = _only(path, [n for n in names if n.endswith(".json")], ".json")
        wkt_name = _only(path, [n for n in names if n.endswith(".wkt")], ".wkt")
        return json.loads(archive.read(json_name)), archive.read(wkt_name).decode().strip()


def _only(path: pathlib.Path, names: list[str], suffix: str) -> str:
    if len(names) != 1:
        raise ValueError(f"{path}: expected exactly one {suffix} file, found {len(names)}: {names}")
    return names[0]


def _params(entry: dict) -> dict:
    params = entry.get("parameters") or {}
    return json.loads(params) if isinstance(params, str) else params


# --- geometry --------------------------------------------------------------


def _ring(coords) -> list[list[float]]:
    """A ring as ``[[x, y], ...]`` without the closing point."""
    points = [[point[0], point[1]] for point in coords]
    return points[:-1] if len(points) > 3 and points[0] == points[-1] else points


def _region_polygons(walkable) -> dict[str, Polygon]:
    polygons = list(getattr(walkable, "geoms", [walkable]))
    if len(polygons) == 1:
        return {"floor": polygons[0]}
    return {f"floor_{i}": polygon for i, polygon in enumerate(polygons)}


def _geometry(ctx: _Context) -> dict:
    if len(ctx.regions) > 1:
        ctx.note("geometry: the walkable area has several parts; each is a region, and several regions are not supported yet")
    regions = [
        {
            "id": name,
            "height": 0.0,
            "boundary": _ring(polygon.exterior.coords),
            "holes": [_ring(hole.coords) for hole in polygon.interiors],
        }
        for name, polygon in ctx.regions.items()
    ]
    return {"regions": regions}


def _place(ctx: _Context, key: str, coords) -> tuple[str, list] | None:
    """Region and boundary of an old polygon, or None (with a note) if v3 cannot hold it."""
    polygon = Polygon(coords) if coords and len(coords) >= 3 else Polygon()
    if not polygon.is_valid or polygon.area == 0:
        ctx.note(f"{key}: its polygon is empty or invalid; dropped")
        return None
    overlaps = {name: polygon.intersection(r).area for name, r in ctx.regions.items()}
    region = max(overlaps, key=lambda name: overlaps[name])
    if overlaps[region] == 0:
        ctx.note(f"{key}: lies outside the walkable area; dropped")
        return None
    return region, _ring(coords)


# --- simulation and model --------------------------------------------------


def _simulation(ctx: _Context) -> dict:
    settings = ctx.old.get("config", {}).get("simulation_settings", {})
    values = {
        "seed": ctx.old.get("seed", settings.get("baseSeed")),
        "dt": ctx.sim_params.get("dt"),
        "max_time": ctx.sim_params.get("max_simulation_time"),
    }
    missing = [key for key, value in values.items() if value is None]
    if not (ctx.sim_params.get("model_type") or ctx.old.get("model_type")):
        missing.append("model.type")
    if missing:
        written = ", ".join(
            f"{k}={LOADER_DEFAULTS.get(k, 'CollisionFreeSpeedModelTordeux2016')}" for k in missing
        )
        ctx.note(f"simulation: {', '.join(missing)} was left to the loader; written as {written}")
    sim = {key: LOADER_DEFAULTS[key] if value is None else value for key, value in values.items()}
    sim["seed"] = int(sim["seed"])
    return sim


def _model(ctx: _Context) -> dict:
    if ctx.engine_type not in V3_MODEL_NAMES:
        raise ValueError(
            f"unknown model type {ctx.engine_type!r}; the old format knows "
            f"{', '.join(V3_MODEL_NAMES)}"
        )
    params = ctx.sim_params
    agent_defaults = {}
    for field, (keys, _) in PER_AGENT_FIELDS.get(ctx.engine_type, {}).items():
        value = next((params[k] for k in keys if params.get(k) is not None), None)
        if value is not None:
            agent_defaults[field] = value
    parameters = {
        name: params[key]
        for name, key in _MODEL_LEVEL_KEYS.get(ctx.engine_type, {}).items()
        if params.get(key) is not None
    }
    model: dict[str, Any] = {"type": V3_MODEL_NAMES[ctx.engine_type]}
    if parameters:
        model["parameters"] = parameters
    if agent_defaults:
        model["agent_defaults"] = agent_defaults
    return model


# --- ids and order ---------------------------------------------------------


def _suffix(key: str, prefix: str) -> int | None:
    match = re.fullmatch(re.escape(prefix) + r"(\d+)", str(key))
    return int(match.group(1)) if match else None


def _ordered(ctx: _Context, section: dict, prefix: str, label: str) -> list[str]:
    """Keys sorted by their numeric suffix; document order if any key has none."""
    numbers = [_suffix(key, prefix) for key in section]
    if None in numbers:
        return list(section)
    ordered = [key for _, key in sorted(zip(numbers, section, strict=True))]
    if ordered != list(section):
        ctx.note(
            f"{label}: written in id order; the engine adds them in that order, not the file's"
        )
    return ordered


def _note_engine_ids(ctx: _Context, v3: dict) -> None:
    for (section, name), engine_id in engine_ids(v3).items():
        if section in SEED_SECTIONS and name != engine_id:
            ctx.note(
                f"{name}: the engine now calls it {engine_id}; draws seeded from the id change"
            )


# --- targets and zones -----------------------------------------------------


def _exits(ctx: _Context) -> dict:
    exits = {}
    old = ctx.old.get("exits", {})
    for key in _ordered(ctx, old, "jps-exits_", "exits"):
        placed = _place(ctx, key, old[key].get("coordinates"))
        if placed is None:
            continue
        exit_: dict[str, Any] = {"areas": [{"region": placed[0], "boundary": placed[1]}]}
        limit = float(old[key].get("max_throughput", 0.0) or 0.0)
        if _normalize_bool(old[key].get("enable_throughput_throttling", False)) and limit > 0:
            exit_["max_throughput"] = limit
        exits[key] = exit_
    return exits


def _checkpoint_mode(cp: dict) -> dict:
    """The checkpoint's behaviour after the engine's normalisation."""
    wait, throttle, speed = _normalize_checkpoint_mode(
        cp.get("waiting_time", 0),
        cp.get("enable_throughput_throttling", False),
        cp.get("speed_factor", 1.0),
    )
    return {
        "waiting_time": wait,
        "enable_throughput_throttling": throttle,
        "max_throughput": float(cp.get("max_throughput", 1.0) or 0.0),
        "speed_factor": speed,
    }


def _waiting(ctx: _Context, key: str, cp: dict, wait: float) -> dict:
    name = cp.get("waiting_time_distribution", "constant")
    if name == "gaussian":
        return {"distribution": "gaussian", "mean": wait, "std": cp.get("waiting_time_std", 1.0)}
    if name != "constant":
        ctx.note(f"{key}: waiting time distribution {name!r} ran as constant; written as constant")
    return {"distribution": "constant", "mean": wait}


def _waypoints(ctx: _Context) -> dict:
    waypoints = {}
    old = ctx.old.get("checkpoints") or ctx.old.get("waiting_polygons") or {}
    for key in _ordered(ctx, old, "jps-checkpoints_", "waypoints"):
        cp = old[key]
        placed = _place(ctx, key, cp.get("coordinates"))
        if placed is None:
            continue
        area = {"region": placed[0], "boundary": placed[1]}
        waypoint: dict[str, Any] = {"areas": [area]}
        mode = _checkpoint_mode(cp)
        if mode["waiting_time"] > 0:
            waypoint["waiting_time"] = _waiting(ctx, key, cp, mode["waiting_time"])
        elif mode["enable_throughput_throttling"] and mode["max_throughput"] > 0:
            waypoint["max_throughput"] = mode["max_throughput"]
        elif abs(mode["speed_factor"] - 1.0) > 1e-9:
            _slowing_zone(ctx, key, area, mode["speed_factor"])
        if cp.get("shape") == "circle":
            circle = {"center": cp.get("center"), "radius": cp.get("radius")}
            ctx.editor.setdefault("circles", {})[key] = circle
        waypoints[key] = waypoint
    return waypoints


def _slowing_zone(ctx: _Context, key: str, area: dict, factor: float) -> None:
    if factor <= 0:
        ctx.note(f"{key}: speed_factor {factor} stops agents; v3 cannot express it, dropped")
        return
    taken = set(ctx.old.get("zones") or {}) | set(ctx.extra_zones)
    n = len(taken)
    while f"jps-zones_{n}" in taken:
        n += 1
    zone_id = f"jps-zones_{n}"
    ctx.extra_zones[zone_id] = {**area, "speed_factor": factor}
    ctx.note(f"{key}: speed_factor {factor} becomes zone {zone_id} on the same area")


def _zones(ctx: _Context) -> dict:
    zones = {}
    old = ctx.old.get("zones") or {}
    for key in _ordered(ctx, old, "jps-zones_", "zones"):
        factor = _normalize_speed_factor(old[key].get("speed_factor", 1.0))
        placed = _place(ctx, key, old[key].get("coordinates"))
        if placed is None:
            continue
        if factor <= 0:
            ctx.note(f"{key}: speed_factor {factor} stops agents; v3 cannot express it, dropped")
            continue
        zones[key] = {"region": placed[0], "boundary": placed[1], "speed_factor": factor}
    return {**zones, **ctx.extra_zones}


# --- profiles --------------------------------------------------------------


def _sampled(mean, distribution, std) -> dict:
    if distribution == "gaussian" and std:
        return {"distribution": "gaussian", "mean": mean, "std": std}
    return {"distribution": "constant", "mean": mean}


def _agent_defaults(ctx: _Context) -> tuple[float, float]:
    """Radius and speed an area without its own values runs with."""
    radius, speed = 0.2, 1.2
    if ctx.complete:
        return radius, speed
    first = next(
        (_params(d) for d in ctx.old.get("distributions", {}).values() if "parameters" in d), {}
    )
    radius = first.get("radius", radius)
    speed = float(_speed_param(first, "desired_speed", "v0", speed))
    return ctx.sim_params.get("radius", radius), ctx.sim_params.get("v0", speed)


def _area_profile(ctx: _Context, key: str, params: dict) -> dict:
    radius, speed = _agent_defaults(ctx)
    profile = {
        "radius": _sampled(
            params.get("radius", radius),
            params.get("radius_distribution", "constant"),
            params.get("radius_std"),
        ),
        "desired_speed": _sampled(
            _speed_param(params, "desired_speed", "v0", speed),
            _speed_param(params, "desired_speed_distribution", "v0_distribution", "constant"),
            _speed_param(params, "desired_speed_std", "v0_std", None),
        ),
    }
    overrides = (params.get(OVERRIDES_KEY) or {}).get(ctx.engine_type) or {}
    for field, value in overrides.items():
        profile[field] = {"distribution": "constant", "mean": value}
    if overrides:
        ctx.note(
            f"{key}: per-area model parameters ({', '.join(overrides)}) go into its profile; per-profile model fields are not supported yet"
        )
    return profile


def _old_profile(spec: dict) -> dict:
    return {field: _old_sampled(spec[field]) for field in ("radius", "desired_speed")}


def _old_sampled(entry: dict) -> dict:
    """A profile entry; a gaussian without std, which gave the mean, becomes constant."""
    if entry.get("distribution") == "gaussian" and entry.get("std") is None:
        return _sampled(entry.get("mean"), "constant", None)
    return {
        k: v for k, v in entry.items() if k in ("distribution", "mean", "std") and v is not None
    }


def _profile_id(profiles: dict, profile: dict) -> str:
    """Id of an identical profile, or of a profile added for it."""
    for name, existing in profiles.items():
        if existing == profile:
            return name
    n = len(profiles)
    while f"profile_{n}" in profiles:
        n += 1
    profiles[f"profile_{n}"] = profile
    return f"profile_{n}"


def _area_mix(ctx: _Context, key: str, params: dict, profiles: dict) -> list[dict]:
    mix = params.get("population_mix")
    if not mix:
        profile = _area_profile(ctx, key, params)
        return [{"profile": _profile_id(profiles, profile), "share": 1}]
    if params.get(OVERRIDES_KEY):
        ctx.note(f"{key}: per-area model parameters next to a population mix are dropped")
    return [{"profile": item["profile"], "share": item["share"]} for item in mix]


def _max_radius(ctx: _Context, params: dict, profiles: dict, mix: list[dict]) -> float:
    """The placement radius the old run used, from the engine's own rule."""
    if not params.get("population_mix"):
        return _get_max_agent_radius({"radius": profiles[mix[0]["profile"]]["radius"]["mean"]})
    groups = resolve_groups(params["population_mix"], ctx.old.get("population_profiles") or {})
    return _get_max_agent_radius({GROUPS_KEY: groups})


# --- start areas -----------------------------------------------------------


def _spawn_area(ctx: _Context, coords):
    polygon = Polygon(coords)
    if ctx.complete:
        return shapely.intersection(polygon, ctx.walkable)
    holes = [Polygon(hole) for r in ctx.regions.values() for hole in r.interiors]
    return _fallback_spawn_area(polygon, ctx.walkable, unary_union(holes) if holes else None)


def _count(ctx: _Context, key: str, params: dict, spawn, radius: float) -> int:
    mode, number = _get_distribution_mode_and_count(params)
    if mode == "by_number":
        return number
    percentage = _get_distribution_percentage(params)
    count = max(1, int(_estimate_max_capacity(spawn, radius) * percentage / 100))
    ctx.note(f"{key}: {percentage} % of the estimated capacity is written as {count} agents")
    return count


def _arrivals(ctx: _Context, key: str, params: dict, count: int) -> list[dict]:
    area_strict = bool(params.get("strict_spawning", False))
    windows = []
    for window in _flow_windows(params, count):
        entry = {
            "start": window["flow_start_time"],
            "end": window["flow_end_time"],
            "number": window["number"],
        }
        if area_strict or window.get("strict"):
            entry["strict"] = True
        windows.append(entry)
    if len(windows) > 1:
        ctx.note(
            f"{key}: {len(windows)} arrival windows; the old app spread their agents over "
            "one span, the converted file creates them per window"
        )
    return windows


def _premovement(ctx: _Context, key: str, params: dict) -> dict | None:
    if not params.get("use_premovement", False):
        return None
    name = params.get("premovement_distribution", "gamma")
    a, b = params.get("premovement_param_a"), params.get("premovement_param_b")
    if a is None or b is None:
        a, b = _PRESETS.get(name, _PRESETS["gamma"])
        ctx.note(f"{key}: pre-movement without parameters ran with the {name} preset a={a}, b={b}")
    pre = {"distribution": name, "a": a, "b": b}
    if params.get("premovement_seed") is not None:
        pre["seed"] = params["premovement_seed"]
    return pre


def _start_area(ctx: _Context, key: str, entry: dict, profiles: dict) -> dict | None:
    params = _params(entry)
    placed = _place(ctx, key, entry.get("coordinates"))
    if placed is None:
        return None
    mix = _area_mix(ctx, key, params, profiles)
    count = _count(
        ctx,
        key,
        params,
        _spawn_area(ctx, entry["coordinates"]),
        _max_radius(ctx, params, profiles, mix),
    )
    if count <= 0:
        ctx.note(f"{key}: has no agents; dropped")
        return None
    area: dict[str, Any] = {"region": placed[0], "boundary": placed[1], "profiles": mix}
    if params.get("use_flow_spawning", False):
        area["arrivals"] = _arrivals(ctx, key, params, count)
        initial = int(params.get("initial_number", 0) or 0)
        if initial > 0:
            area["initial"] = {"number": initial}
    else:
        area["initial"] = {"number": count}
    pre = _premovement(ctx, key, params)
    if pre is not None:
        area["premovement"] = pre
    return area


def _start_areas(ctx: _Context, profiles: dict) -> dict:
    old = ctx.old.get("distributions") or {}
    areas = {}
    for key in _ordered(ctx, old, "jps-distributions_", "start_areas"):
        area = _start_area(ctx, key, old[key], profiles)
        if area is not None:
            areas[key] = area
    return areas


# --- routes ----------------------------------------------------------------


def _journey_routes(ctx: _Context, targets: set) -> dict:
    """journeys_v2 as routes, with references to targets that do not exist removed."""
    routes = {}
    for journey in ctx.old.get("journeys_v2") or []:
        sequence = journey.get("sequence") or []
        kept = [target for target in sequence if target in targets]
        if len(kept) < len(sequence):
            ctx.note(f"{journey['id']}: stops that are not exits or waypoints are removed")
        if not kept:
            ctx.note(f"{journey['id']}: has no targets left; dropped")
            continue
        routes[journey["id"]] = {"targets": kept}
        display = {k: journey[k] for k in ("name", "color") if k in journey}
        if display:
            ctx.editor.setdefault("routes", {})[journey["id"]] = display
    return routes


def _assign_journey_weights(ctx: _Context, areas: dict, routes: dict) -> None:
    old = ctx.old.get("distributions") or {}
    for key, area in areas.items():
        weights = old[key].get("journey_weights") or []
        kept = [
            {"route": w["journey_id"], "weight": w["weight"]}
            for w in weights
            if w.get("journey_id") in routes and float(w.get("weight", 0)) > 0
        ]
        if len(kept) < len(weights):
            ctx.note(f"{key}: route weights that are zero or name no route are removed")
        if kept:
            area["routes"] = kept


def _behaviour_chain(ctx: _Context, waypoints: dict) -> list[str]:
    """Checkpoints the old fallback path sent every agent through, in file order."""
    old = ctx.old.get("checkpoints") or ctx.old.get("waiting_polygons") or {}
    return [
        k for k in old if k in waypoints and _checkpoint_carries_behavior(_checkpoint_mode(old[k]))
    ]


def _nearest_exit_split(ctx: _Context, coords, exits: dict) -> dict[str, int]:
    """How many points of a grid over the spawn area have each exit nearest."""
    spawn = _spawn_area(ctx, coords)
    x0, y0, x1, y1 = spawn.bounds
    points = [
        (x0 + (i + 0.5) * (x1 - x0) / GRID, y0 + (j + 0.5) * (y1 - y0) / GRID)
        for i in range(GRID)
        for j in range(GRID)
    ]
    inside = [p for p in points if spawn.contains(Point(p))] or [
        spawn.representative_point().coords[0]
    ]
    geometries = {k: Polygon(ctx.old["exits"][k]["coordinates"]) for k in exits}
    split: dict[str, int] = {}
    for point in inside:
        nearest = _find_nearest_exit(point, exit_geometries=geometries)
        split[nearest] = split.get(nearest, 0) + 1
    return split


def _draws_change(areas: dict, profiles: dict) -> bool:
    """Whether the routed path places or samples differently from the old fallback path.

    The fallback path seeds by area index, the routed path by area id; the two
    agree only for one start area with one constant profile and no arrivals.
    """
    if len(areas) > 1:
        return True
    area = next(iter(areas.values()))
    specs = [spec for item in area["profiles"] for spec in profiles[item["profile"]].values()]
    sampled = any(spec["distribution"] != "constant" for spec in specs)
    return "arrivals" in area or len(area["profiles"]) > 1 or sampled


def _implied_routes(
    ctx: _Context, areas: dict, exits: dict, chain: list[str], profiles: dict
) -> dict:
    """The route the old fallback path implied: the waiting waypoints, then the nearest exit."""
    note = f"routes: the file has none; the implied route through {', '.join(chain)} to the nearest exit is written explicitly"
    if _draws_change(areas, profiles):
        note += (
            "; placement and random draws now follow the routed path and differ from the old run"
        )
    ctx.note(note)
    route_of = {exit_id: f"jps-journeys_{n}" for n, exit_id in enumerate(exits)}
    used: set[str] = set()
    old = ctx.old["distributions"]
    for key, area in areas.items():
        split = _nearest_exit_split(ctx, old[key]["coordinates"], exits)
        if len(split) == 1:
            area["routes"] = [{"route": route_of[next(iter(split))], "weight": 1}]
        else:
            area["routes"] = [{"route": route_of[e], "weight": n} for e, n in split.items()]
            ctx.note(
                f"{key}: exit choice depended on the spawn position; the route weights are approximate"
            )
        used.update(split)
    return {route_of[e]: {"targets": [*chain, e]} for e in exits if e in used}


def _routes(ctx: _Context, areas: dict, exits: dict, waypoints: dict, profiles: dict) -> dict:
    if ctx.old.get("journeys"):
        ctx.note("journeys: the old stage lists had no effect at run time and are not carried over")
    if ctx.old.get("transitions"):
        ctx.note(
            "transitions: the old transitions had no effect at run time and are not carried over"
        )
    if ctx.complete:
        routes = _journey_routes(ctx, set(exits) | set(waypoints))
        _assign_journey_weights(ctx, areas, routes)
        return routes
    chain = _behaviour_chain(ctx, waypoints)
    if not (chain and exits and areas):
        return {}
    return _implied_routes(ctx, areas, exits, chain, profiles)


# --- entry point -----------------------------------------------------------


def _editor(ctx: _Context) -> dict:
    if ctx.old.get("obstacles"):
        ctx.note(
            "obstacles: not carried over; their outlines are already holes of the walkable area"
        )
    ui_state = ctx.old.get("config", {}).get("ui_state")
    if ui_state:
        ctx.editor["ui_state"] = ui_state
    return ctx.editor


def _old_profiles(ctx: _Context) -> dict:
    return {
        name: _old_profile(spec)
        for name, spec in (ctx.old.get("population_profiles") or {}).items()
    }


def convert(old: dict, walkable_wkt: str) -> tuple[dict, list[str]]:
    """Return the v3 document of an old scenario and the notes on what changed."""
    ctx = _Context(old, walkable_wkt)
    profiles = _old_profiles(ctx)
    v3: dict[str, Any] = {
        "format_version": 3,
        "geometry": _geometry(ctx),
        "simulation": _simulation(ctx),
        "model": _model(ctx),
    }
    exits, waypoints = _exits(ctx), _waypoints(ctx)
    zones = _zones(ctx)
    areas = _start_areas(ctx, profiles)
    routes = _routes(ctx, areas, exits, waypoints, profiles)
    sections = {
        "agent_profiles": profiles,
        "exits": exits,
        "waypoints": waypoints,
        "zones": zones,
        "start_areas": areas,
        "routes": routes,
        "editor": _editor(ctx),
    }
    v3.update({name: value for name, value in sections.items() if value or name == "start_areas"})
    _note_engine_ids(ctx, v3)
    return v3, ctx.notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input", help="old scenario: directory, zip or self-contained JSON")
    parser.add_argument("output", help="v3 scenario.json to write")
    args = parser.parse_args(argv)
    old, walkable_wkt = read_old_file(args.input)
    try:
        v3, notes = convert(old, walkable_wkt)
    except ValueError as exc:
        raise SystemExit(f"{args.input}: {exc}") from exc
    pathlib.Path(args.output).write_text(json.dumps(v3, indent=2) + "\n", encoding="utf-8")
    for note in notes:
        print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
