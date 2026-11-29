"""Translate a scenario format v3 document into the engine's input.

``to_engine_input`` returns the dictionary ``initialize_simulation_from_json``
consumes and the walkable area as WKT. Each ``_translate_*`` function covers
one section of the format. Anything the engine cannot express raises
:class:`ScenarioFormatError` with the path of the offending entry.
"""

from __future__ import annotations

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

PROFILE_FIELDS = ("radius", "desired_speed")
# Engine id prefix per section; the engine routes by these prefixes.
_ID_PREFIXES = {
    "start_areas": "jps-distributions_",
    "exits": "jps-exits_",
    "waypoints": "jps-checkpoints_",
    "zones": "jps-zones_",
    "routes": "jps-journeys_",
    "profiles": "profile_",
}
Ids = dict[tuple[str, str], str]
_NOT_YET = "not supported yet"


def _fail(path: str, message: str) -> ScenarioFormatError:
    return ScenarioFormatError(path, message)


def _ring(boundary: list) -> list[list[float]]:
    ring = [list(point) for point in boundary]
    return ring if ring[0] == ring[-1] else ring + [ring[0]]


# --- engine ids ------------------------------------------------------------


def engine_ids(data: dict) -> Ids:
    """Map ``(section, v3 id)`` to the engine id, numbered per section in document order.

    Sections: ``start_areas``, ``exits``, ``waypoints`` (only those a route
    names), ``zones``, ``routes`` and ``profiles``. Keying by section lets a
    start area and a zone share a v3 id.
    """
    used = _waypoints_in_routes(data)
    sections = {
        "start_areas": list(data["start_areas"]),
        "exits": list(data.get("exits", {})),
        "waypoints": [name for name in data.get("waypoints", {}) if name in used],
        "zones": list(data.get("zones", {})),
        "routes": list(data.get("routes", {})),
        "profiles": list(data.get("agent_profiles", {})),
    }
    return {
        (section, name): f"{_ID_PREFIXES[section]}{n}"
        for section, names in sections.items()
        for n, name in enumerate(names)
    }


# --- geometry --------------------------------------------------------------


def _check_single_region(data: dict) -> None:
    geometry = data["geometry"]
    if len(geometry["regions"]) > 1 or geometry.get("connectors"):
        raise _fail("geometry", f"several regions and connectors are {_NOT_YET}")


def _region_polygon(data: dict) -> Polygon:
    region = data["geometry"]["regions"][0]
    return Polygon(region["boundary"], region.get("holes", []))


def _target_polygon(path: str, areas: list[dict]) -> list[list[float]]:
    """The union of a target's areas as one ring."""
    if len(areas) == 1:
        return _ring(areas[0]["boundary"])
    union = unary_union([Polygon(area["boundary"]) for area in areas])
    if not isinstance(union, Polygon) or union.interiors:
        raise _fail(path, f"several separate areas of one target are {_NOT_YET}")
    return [list(point) for point in union.exterior.coords]


# --- model and simulation settings -----------------------------------------


def model_keys(engine_type: str) -> dict[str, str]:
    agent_keys = {
        field: keys[0] for field, (keys, _) in PER_AGENT_FIELDS.get(engine_type, {}).items()
    }
    return {**agent_keys, **_MODEL_LEVEL_KEYS.get(engine_type, {})}


def model_section(engine_type: str, name: str) -> str | None:
    """The ``model`` section a v3 parameter name belongs to, or None if unknown."""
    if name in PER_AGENT_FIELDS.get(engine_type, {}) or name in PROFILE_FIELDS:
        return "agent_defaults"
    if name in _MODEL_LEVEL_KEYS.get(engine_type, {}):
        return "parameters"
    return None


def _translate_model(data: dict) -> dict[str, Any]:
    model = data["model"]
    engine_type = ENGINE_MODEL_NAMES[model["type"]]
    known = model_keys(engine_type)
    params: dict[str, Any] = {}
    for section in ("parameters", "agent_defaults"):
        for name, value in model.get(section, {}).items():
            _check_model_section(model["type"], engine_type, section, name)
            if name in PROFILE_FIELDS:
                continue
            params[known[name]] = value
    return {"model_type": engine_type, **params}


def _check_model_section(model_type: str, engine_type: str, section: str, name: str) -> None:
    path = f"model.{section}.{name}"
    home = model_section(engine_type, name)
    if home is None:
        raise _fail(path, f"not a parameter of {model_type}")
    if home != section:
        kind = "a per-agent field" if home == "agent_defaults" else "a model-level parameter"
        raise _fail(path, f"is {kind} of {model_type}; it belongs under model.{home}")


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


def _translate_exits(data: dict, ids: Ids) -> dict[str, dict]:
    return {
        ids["exits", name]: {
            "type": "polygon",
            "coordinates": _target_polygon(f"exits.{name}", target["areas"]),
            **_throughput(target),
        }
        for name, target in data.get("exits", {}).items()
    }


def _waiting(wait: dict) -> dict[str, Any]:
    out = {"waiting_time": wait["mean"], "waiting_time_distribution": wait["distribution"]}
    # Explicit, so the engine's default std of 1.0 never applies.
    out["waiting_time_std"] = wait.get("std", 0.0)
    return out


def _translate_waypoints(data: dict, ids: Ids) -> dict[str, dict]:
    checkpoints = {}
    for name, target in data.get("waypoints", {}).items():
        if ("waypoints", name) not in ids:
            continue
        checkpoint = {
            "type": "polygon",
            "coordinates": _target_polygon(f"waypoints.{name}", target["areas"]),
        }
        if "waiting_time" in target:
            checkpoint.update(_waiting(target["waiting_time"]))
        if "max_throughput" in target:
            checkpoint.update(_throughput(target))
        checkpoints[ids["waypoints", name]] = checkpoint
    return checkpoints


def _translate_zones(data: dict, region: Polygon, ids: Ids) -> dict[str, dict]:
    zones = {}
    for name, zone in data.get("zones", {}).items():
        boundary = zone.get("boundary") or list(region.exterior.coords)
        zones[ids["zones", name]] = {
            "type": "polygon",
            "coordinates": _ring(boundary),
            "speed_factor": zone["speed_factor"],
        }
    return zones


# --- routes ----------------------------------------------------------------


def _check_has_exit(data: dict) -> None:
    if not data.get("exits"):
        raise _fail("exits", f"a scenario without an exit is {_NOT_YET}")


def _check_routes_end_in_exits(data: dict) -> None:
    exits = data.get("exits", {})
    for name, route in data.get("routes", {}).items():
        if route["targets"][-1] not in exits:
            raise _fail(f"routes.{name}", f"a route that does not end in an exit is {_NOT_YET}")


def _check_routes_visit_targets_once(data: dict) -> None:
    for name, route in data.get("routes", {}).items():
        if len(set(route["targets"])) < len(route["targets"]):
            raise _fail(
                f"routes.{name}", f"a target that appears twice in one route is {_NOT_YET}"
            )


def _translate_routes(data: dict, ids: Ids) -> list[dict]:
    return [
        {"id": ids["routes", name], "sequence": [_target_id(ids, t) for t in route["targets"]]}
        for name, route in data.get("routes", {}).items()
    ]


def _target_id(ids: Ids, name: str) -> str:
    """Engine id of an exit or waypoint; the two share one v3 namespace."""
    return ids["exits", name] if ("exits", name) in ids else ids["waypoints", name]


def _waypoints_in_routes(data: dict) -> set[str]:
    named = {target for route in data.get("routes", {}).values() for target in route["targets"]}
    return named & set(data.get("waypoints", {}))


# --- profiles --------------------------------------------------------------


def _translate_profiles(data: dict, ids: Ids) -> dict[str, dict]:
    profiles = {}
    for name, profile in data.get("agent_profiles", {}).items():
        for field in profile:
            if field not in PROFILE_FIELDS:
                raise _fail(
                    f"agent_profiles.{name}.{field}", f"per-profile model fields are {_NOT_YET}"
                )
        profiles[ids["profiles", name]] = _complete_profile(name, profile, data["model"])
    return profiles


def _distribution(spec: dict) -> dict:
    """The keys the engine reads from a sampled distribution."""
    return {key: spec[key] for key in ("distribution", "mean", "std") if key in spec}


def _complete_profile(name: str, profile: dict, model: dict) -> dict:
    """The profile with radius and desired speed; gaps come from agent_defaults."""
    defaults = model.get("agent_defaults", {})
    complete = {}
    for field in PROFILE_FIELDS:
        if field in profile:
            complete[field] = _distribution(profile[field])
        elif field in defaults:
            complete[field] = {"distribution": "constant", "mean": defaults[field]}
        else:
            raise _fail(f"agent_profiles.{name}", f"{field} is missing and has no agent default")
    return complete


def _percentages(shares: list[float]) -> list[int]:
    """Whole percentages totalling 100, by largest remainder."""
    total = sum(shares)
    exact = [share / total * 100 for share in shares]
    floors = [math.floor(value + 1e-9) for value in exact]
    order = sorted(range(len(shares)), key=lambda i: (floors[i] - exact[i], i))
    for i in order[: 100 - sum(floors)]:
        floors[i] += 1
    return floors


def _translate_mix(path: str, profiles: list[dict], ids: Ids) -> list[dict]:
    shares = _percentages([item["share"] for item in profiles])
    for i, share in enumerate(shares):
        if share < 1:
            raise _fail(f"{path}.profiles[{i}].share", "must come to at least 1 %")
    return [
        {"profile": ids["profiles", item["profile"]], "share": share}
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
        "flow_schedule": [_flow_window(w) for w in windows],
        "number": sum(w["number"] for w in windows),
        "flow_start_time": windows[0]["start"],
        "flow_end_time": windows[-1]["end"],
    }
    if initial:
        params["initial_number"] = initial
    return params


def _flow_window(window: dict) -> dict[str, Any]:
    entry = {
        "flow_start_time": window["start"],
        "flow_end_time": window["end"],
        "number": window["number"],
    }
    if window.get("strict"):
        entry["strict"] = True
    return entry


def _premovement_params(pre: dict) -> dict[str, Any]:
    return {
        "use_premovement": True,
        "premovement_distribution": pre["distribution"],
        "premovement_param_a": pre["a"],
        "premovement_param_b": pre["b"],
        "premovement_seed": pre.get("seed"),
    }


def _start_area_params(
    path: str, area: dict, region: Polygon, ids: Ids, defaults: dict
) -> dict[str, Any]:
    initial = _initial_number(path, area, region) if "initial" in area else 0
    params: dict[str, Any] = {"number": initial, "distribution_mode": "by_number"}
    if "arrivals" in area:
        params.update(_arrival_params(area, initial))
    if "premovement" in area:
        params.update(_premovement_params(area["premovement"]))
    if "profiles" in area:
        params["population_mix"] = _translate_mix(path, area["profiles"], ids)
    else:
        # Without profiles the engine reads radius and speed from the area.
        params.update({field: defaults[field] for field in PROFILE_FIELDS if field in defaults})
    return params


def _translate_start_areas(data: dict, region: Polygon, ids: Ids) -> dict[str, dict]:
    areas = {}
    defaults = data["model"].get("agent_defaults", {})
    for name, area in data["start_areas"].items():
        path = f"start_areas.{name}"
        entry: dict[str, Any] = {
            "type": "polygon",
            "coordinates": _ring(area["boundary"]),
            "parameters": _start_area_params(path, area, region, ids, defaults),
        }
        if "routes" in area:
            entry["journey_weights"] = [
                {"journey_id": ids["routes", item["route"]], "weight": item["weight"]}
                for item in area["routes"]
            ]
        areas[ids["start_areas", name]] = entry
    return areas


# --- entry point -----------------------------------------------------------


def to_engine_input(data: dict) -> tuple[dict, str]:
    """Return the engine's input dictionary and the walkable area as WKT."""
    validate(data)
    _check_single_region(data)
    _check_has_exit(data)
    _check_routes_end_in_exits(data)
    _check_routes_visit_targets_once(data)
    region = _region_polygon(data)
    ids = engine_ids(data)
    engine = {
        "config": _translate_simulation(data),
        "exits": _translate_exits(data, ids),
        "checkpoints": _translate_waypoints(data, ids),
        "zones": _translate_zones(data, region, ids),
        "distributions": _translate_start_areas(data, region, ids),
        "journeys_v2": _translate_routes(data, ids),
        "population_profiles": _translate_profiles(data, ids),
    }
    return engine, region.wkt
