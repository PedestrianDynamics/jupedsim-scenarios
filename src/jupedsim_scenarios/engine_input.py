"""Translate a scenario format v3 document into the engine's input.

``to_engine_input`` returns the dictionary ``initialize_simulation_from_json``
consumes and the walkable area as WKT. Each ``_translate_*`` function covers
one section of the format. Anything the engine cannot express raises
:class:`ScenarioFormatError` with the path of the offending entry.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from shapely.geometry import Polygon
from shapely.ops import unary_union

from .agent_parameters import PER_AGENT_FIELDS
from .format_v3 import ScenarioFormatError, validate

# v3 names a model by its JuPedSim 2.0 class; the engine's JSON still uses
# the names of the earlier library versions.
ENGINE_MODEL_NAMES = {
    "CollisionFreeSpeedModelTordeux2016": "CollisionFreeSpeedModel",
    "CollisionFreeSpeedModel": "CollisionFreeSpeedModelV2",
    "MotivationCollisionFreeSpeedModel": "CollisionFreeSpeedModelV3",
    "GeneralizedCentrifugalForceModel": "GeneralizedCentrifugalForceModel",
    "SocialForceModel": "SocialForceModel",
    "AnticipationVelocityModel": "AnticipationVelocityModel",
    "WarpDriverModel": "WarpDriverModel",
}


def _prefixed(prefix: str, names: tuple[str, ...]) -> dict[str, str]:
    return {name: f"{prefix}{name}" for name in names}


# Model-level parameters (not per agent): v3 name -> settings key.
_MODEL_LEVEL_KEYS: dict[str, dict[str, str]] = {
    "CollisionFreeSpeedModel": {
        "strength_neighbor_repulsion": "strength_neighbor_repulsion",
        "range_neighbor_repulsion": "range_neighbor_repulsion",
    },
    "GeneralizedCentrifugalForceModel": _prefixed(
        "gcfm_",
        (
            "strength_neighbor_repulsion",
            "strength_geometry_repulsion",
            "max_neighbor_interaction_distance",
            "max_geometry_interaction_distance",
            "max_neighbor_repulsion_force",
            "max_geometry_repulsion_force",
        ),
    ),
    "SocialForceModel": _prefixed("sfm_", ("body_force", "friction")),
    "WarpDriverModel": _prefixed(
        "wd_",
        (
            "time_horizon",
            "step_size",
            "sigma",
            "time_uncertainty",
            "velocity_uncertainty_x",
            "velocity_uncertainty_y",
        ),
    ),
}

_PROFILE_FIELDS = ("radius", "desired_speed")
_PLAN_B = "need plan B"


def _fail(path: str, message: str) -> ScenarioFormatError:
    return ScenarioFormatError(path, message)


def _ring(boundary: list) -> list[list[float]]:
    ring = [list(point) for point in boundary]
    return ring if ring[0] == ring[-1] else ring + [ring[0]]


# --- geometry --------------------------------------------------------------


def _check_single_region(data: dict) -> None:
    geometry = data["geometry"]
    if len(geometry["regions"]) > 1 or geometry.get("connectors"):
        raise _fail("geometry", f"several regions and connectors {_PLAN_B}")


def _region_polygon(data: dict) -> Polygon:
    region = data["geometry"]["regions"][0]
    return Polygon(region["boundary"], region.get("holes", []))


def _target_polygon(path: str, areas: list[dict]) -> list[list[float]]:
    """The union of a target's areas as one ring."""
    if len(areas) == 1:
        return _ring(areas[0]["boundary"])
    union = unary_union([Polygon(area["boundary"]) for area in areas])
    if not isinstance(union, Polygon) or union.interiors:
        raise _fail(path, f"several separate areas of one target {_PLAN_B}")
    return [list(point) for point in union.exterior.coords]


# --- model and simulation settings -----------------------------------------


def _model_keys(engine_type: str) -> dict[str, str]:
    agent_keys = {
        field: keys[0] for field, (keys, _) in PER_AGENT_FIELDS.get(engine_type, {}).items()
    }
    return {**agent_keys, **_MODEL_LEVEL_KEYS.get(engine_type, {})}


def _translate_model(data: dict) -> dict[str, Any]:
    model = data["model"]
    engine_type = ENGINE_MODEL_NAMES[model["type"]]
    known = _model_keys(engine_type)
    params: dict[str, Any] = {}
    for section in ("parameters", "agent_defaults"):
        for name, value in model.get(section, {}).items():
            if name not in known:
                raise _fail(f"model.{section}.{name}", f"not a parameter of {model['type']}")
            params[known[name]] = value
    return {"model_type": engine_type, **params}


def _translate_simulation(data: dict) -> dict[str, Any]:
    sim = data["simulation"]
    params = {
        "max_simulation_time": sim["max_time"],
        "dt": sim["dt"],
        **_translate_model(data),
    }
    settings = {"simulationParams": params, "numberOfSimulations": 1, "baseSeed": sim["seed"]}
    return {"simulation_settings": settings}


# --- targets and zones -----------------------------------------------------


def _throughput(target: dict) -> dict[str, Any]:
    limit = target.get("max_throughput")
    return {
        "enable_throughput_throttling": limit is not None,
        "max_throughput": float(limit) if limit is not None else 0.0,
    }


def _translate_exits(data: dict) -> dict[str, dict]:
    return {
        name: {
            "type": "polygon",
            "coordinates": _target_polygon(f"exits.{name}", target["areas"]),
            **_throughput(target),
        }
        for name, target in data.get("exits", {}).items()
    }


def _waiting(wait: dict) -> dict[str, Any]:
    out = {"waiting_time": wait["mean"], "waiting_time_distribution": wait["distribution"]}
    if "std" in wait:
        out["waiting_time_std"] = wait["std"]
    return out


def _translate_waypoints(data: dict, used: set[str]) -> dict[str, dict]:
    checkpoints = {}
    for name, target in data.get("waypoints", {}).items():
        if name not in used:
            continue
        checkpoint = {
            "type": "polygon",
            "coordinates": _target_polygon(f"waypoints.{name}", target["areas"]),
        }
        if "waiting_time" in target:
            checkpoint.update(_waiting(target["waiting_time"]))
        if "max_throughput" in target:
            checkpoint.update(_throughput(target))
        checkpoints[name] = checkpoint
    return checkpoints


def _translate_zones(data: dict, region: Polygon) -> dict[str, dict]:
    zones = {}
    for name, zone in data.get("zones", {}).items():
        boundary = zone.get("boundary") or list(region.exterior.coords)
        zones[name] = {
            "type": "polygon",
            "coordinates": _ring(boundary),
            "speed_factor": zone["speed_factor"],
        }
    return zones


# --- routes ----------------------------------------------------------------


def _check_routes_end_in_exits(data: dict) -> None:
    exits = data.get("exits", {})
    for name, route in data.get("routes", {}).items():
        if route["targets"][-1] not in exits:
            raise _fail(f"routes.{name}", f"a route that does not end in an exit {_PLAN_B}")


def _translate_routes(data: dict) -> list[dict]:
    return [
        {"id": name, "sequence": list(route["targets"])}
        for name, route in data.get("routes", {}).items()
    ]


def _waypoints_in_routes(data: dict) -> set[str]:
    named = {target for route in data.get("routes", {}).values() for target in route["targets"]}
    return named & set(data.get("waypoints", {}))


# --- profiles --------------------------------------------------------------


def _translate_profiles(data: dict) -> dict[str, dict]:
    profiles = copy.deepcopy(data.get("agent_profiles", {}))
    for name, profile in profiles.items():
        for field in profile:
            if field not in _PROFILE_FIELDS:
                raise _fail(
                    f"agent_profiles.{name}.{field}", f"per-profile model fields {_PLAN_B}"
                )
    return profiles


def _percentages(shares: list[float]) -> list[int]:
    """Whole percentages totalling 100, by largest remainder."""
    total = sum(shares)
    exact = [share / total * 100 for share in shares]
    floors = [math.floor(value + 1e-9) for value in exact]
    order = sorted(range(len(shares)), key=lambda i: (floors[i] - exact[i], i))
    for i in order[: 100 - sum(floors)]:
        floors[i] += 1
    return floors


def _translate_mix(path: str, profiles: list[dict]) -> list[dict]:
    shares = _percentages([item["share"] for item in profiles])
    for i, share in enumerate(shares):
        if share < 1:
            raise _fail(f"{path}.profiles[{i}].share", "must come to at least 1 %")
    return [
        {"profile": item["profile"], "share": share}
        for item, share in zip(profiles, shares, strict=True)
    ]


# --- start areas -----------------------------------------------------------


def _initial_number(path: str, area: dict, region: Polygon) -> int:
    initial = area["initial"]
    if "number" in initial:
        return initial["number"]
    covered = Polygon(area["boundary"]).intersection(region).area
    number = round(initial["density"] * covered)
    if number == 0:
        raise _fail(f"{path}.initial.density", "gives no agents for this start area")
    return number


def _arrival_params(area: dict, initial: int) -> dict[str, Any]:
    windows = sorted(area["arrivals"], key=lambda w: (w["start"], w["end"]))
    params: dict[str, Any] = {
        "use_flow_spawning": True,
        "flow_schedule": [
            {"flow_start_time": w["start"], "flow_end_time": w["end"], "number": w["number"]}
            for w in windows
        ],
        "number": sum(w["number"] for w in windows),
        "flow_start_time": windows[0]["start"],
        "flow_end_time": windows[-1]["end"],
    }
    if initial:
        params["initial_number"] = initial
    if any(w.get("strict") for w in windows):
        params["strict_spawning"] = True
    return params


def _premovement_params(pre: dict) -> dict[str, Any]:
    return {
        "use_premovement": True,
        "premovement_distribution": pre["distribution"],
        "premovement_param_a": pre["a"],
        "premovement_param_b": pre["b"],
        "premovement_seed": pre.get("seed"),
    }


def _start_area_params(path: str, area: dict, region: Polygon) -> dict[str, Any]:
    initial = _initial_number(path, area, region) if "initial" in area else 0
    params: dict[str, Any] = {"number": initial, "distribution_mode": "by_number"}
    if "arrivals" in area:
        params.update(_arrival_params(area, initial))
    if "premovement" in area:
        params.update(_premovement_params(area["premovement"]))
    if "profiles" in area:
        params["population_mix"] = _translate_mix(path, area["profiles"])
    return params


def _translate_start_areas(data: dict, region: Polygon) -> dict[str, dict]:
    areas = {}
    for name, area in data["start_areas"].items():
        path = f"start_areas.{name}"
        entry: dict[str, Any] = {
            "type": "polygon",
            "coordinates": _ring(area["boundary"]),
            "parameters": _start_area_params(path, area, region),
        }
        if "routes" in area:
            entry["journey_weights"] = [
                {"journey_id": item["route"], "weight": item["weight"]} for item in area["routes"]
            ]
        areas[name] = entry
    return areas


# --- engine id rules -------------------------------------------------------


def _check_engine_ids(data: dict) -> None:
    """The engine keys targets, zones and start areas in shared maps."""
    targets = set(data.get("exits", {})) | set(data.get("waypoints", {}))
    for name in data.get("zones", {}):
        if name in targets:
            raise _fail(f"zones.{name}", f"id '{name}' is also a target; the engine needs distinct ids")
    taken = targets | set(data.get("zones", {}))
    for name in data["start_areas"]:
        if name in taken:
            raise _fail(
                f"start_areas.{name}", f"id '{name}' is also used elsewhere; the engine needs distinct ids"
            )


# --- entry point -----------------------------------------------------------


def to_engine_input(data: dict) -> tuple[dict, str]:
    """Return the engine's input dictionary and the walkable area as WKT."""
    validate(data)
    _check_single_region(data)
    _check_routes_end_in_exits(data)
    _check_engine_ids(data)
    region = _region_polygon(data)
    engine = {
        "config": _translate_simulation(data),
        "exits": _translate_exits(data),
        "checkpoints": _translate_waypoints(data, _waypoints_in_routes(data)),
        "zones": _translate_zones(data, region),
        "distributions": _translate_start_areas(data, region),
        "journeys_v2": _translate_routes(data),
        "population_profiles": _translate_profiles(data),
    }
    return engine, region.wkt
