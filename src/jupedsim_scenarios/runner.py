"""Load, edit and run scenario files of format v3.

``Scenario`` holds the v3 document; ``ScenarioRunner`` translates it with
``engine_input`` and steps it on the primitives of ``simulation_init``.

Usage::

    from jupedsim_scenarios import load_scenario, run_scenario

    scenario = load_scenario("scenario.zip")
    print(scenario.summary())

    result = run_scenario(scenario)
    print(result.metrics)

    df = result.trajectory_dataframe()
"""

from __future__ import annotations

import contextlib
import contextvars
import itertools
import json
import logging
import numbers
import os
import pathlib
import random
import re
import tempfile
import warnings
import zlib
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from types import MappingProxyType, SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal

import jupedsim as jps
import numpy as np
from shapely import wkt
from shapely.geometry import Polygon

from .agent_parameters import PER_AGENT_FIELDS, _is_number, precedence_warning
from .capacity import DEFAULT_AGENT_RADIUS, max_agents_for_start_area
from .direct_steering_runtime import (
    advance_path_target,
    assign_agent_target,
    check_stage_reached,
    ensure_agent_speed_state,
    extract_agent_xy,
    sample_wait_time,
    set_agent_desired_speed,
    update_checkpoint_speed,
)
from .engine_input import (
    ENGINE_MODEL_NAMES,
    PROFILE_FIELDS,
    engine_ids,
    model_keys,
    model_section,
    to_engine_input,
)
from .format_v3 import (
    MAX_SEED,
    MODEL_TYPES,
    SAMPLED_DISTRIBUTIONS,
    check_arrivals,
    region_polygons,
    validate,
)
from .geometry import area_of
from .population import PopulationMixError
from .simulation_init import (
    _find_nearest_exit,
    _random_point_in_polygon,
    add_steered_agent,
    build_agent_path_state,
    build_geometry,
    create_agent_state,
    dry_run_static_placement,
    initialize_simulation_from_json,
    sample_flow_arrival,
)

if TYPE_CHECKING:
    from .engine import Engine

# Target frame count for ScenarioResult.visualise() when every_nth_frame is
# left to auto: long runs are subsampled so the plotly animation stays
# responsive, short runs play every frame.
_TARGET_ANIMATION_FRAMES = 100

logger = logging.getLogger("jupedsim_scenarios")

# While set, precedence warnings are collected into this dict (settings key
# -> message) instead of logged, so a sweep can report them once per run.
_deferred_precedence: contextvars.ContextVar[dict[str, str] | None] = (
    contextvars.ContextVar("_deferred_precedence", default=None)
)


@contextlib.contextmanager
def _defer_precedence_warnings():
    """Collect precedence warnings instead of logging them; yields the dict."""
    collected: dict[str, str] = {}
    token = _deferred_precedence.set(collected)
    try:
        yield collected
    finally:
        _deferred_precedence.reset(token)


# ---------------------------------------------------------------------------
# Model factory
# ---------------------------------------------------------------------------

# Keys are the model names of the scenario JSON; each maps to the JuPedSim
# class that implements it.
_MODEL_BUILDERS = {
    "CollisionFreeSpeedModel": lambda p: jps.CollisionFreeSpeedModelTordeux2016(
        strength_neighbor_repulsion=p.get("strength_neighbor_repulsion", 2.6),
        range_neighbor_repulsion=p.get("range_neighbor_repulsion", 0.1),
    ),
    # V2 and V3 take their repulsion params per agent (set in
    # simulation_init), so the operational model itself takes no args.
    "CollisionFreeSpeedModelV2": lambda _: jps.CollisionFreeSpeedModel(),
    "CollisionFreeSpeedModelV3": lambda _: jps.MotivationCollisionFreeSpeedModel(),
    "WarpDriverModel": lambda p: jps.WarpDriverModel(
        time_horizon=p.get("wd_time_horizon", 2.0),
        step_size=p.get("wd_step_size", 0.5),
        sigma=p.get("wd_sigma", 0.3),
        time_uncertainty=p.get("wd_time_uncertainty", 0.5),
        velocity_uncertainty_x=p.get("wd_velocity_uncertainty_x", 0.2),
        velocity_uncertainty_y=p.get("wd_velocity_uncertainty_y", 0.2),
    ),
    "AnticipationVelocityModel": lambda _: jps.AnticipationVelocityModel(),
    "GeneralizedCentrifugalForceModel": lambda p: jps.GeneralizedCentrifugalForceModel(
        strength_neighbor_repulsion=p.get("gcfm_strength_neighbor_repulsion", 0.3),
        strength_wall_repulsion=p.get("gcfm_strength_geometry_repulsion", 0.2),
        max_neighbor_interaction_distance=p.get("gcfm_max_neighbor_interaction_distance", 2.0),
        max_geometry_interaction_distance=p.get("gcfm_max_geometry_interaction_distance", 2.0),
        max_neighbor_repulsion_force=p.get("gcfm_max_neighbor_repulsion_force", 9.0),
        max_geometry_repulsion_force=p.get("gcfm_max_geometry_repulsion_force", 3.0),
    ),
    "SocialForceModel": lambda p: jps.SocialForceModel(
        body_force=p.get("sfm_body_force", 120000),
        friction=p.get("sfm_friction", 240000),
    ),
}


def _build_model(model_type: str, sim_params: dict):
    builder = _MODEL_BUILDERS.get(model_type)
    if builder is None:
        raise ValueError(f"Unknown model type: {model_type}. Available: {list(_MODEL_BUILDERS)}")
    return builder(sim_params)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _stable_flow_rng_offset(flow_dist: dict, fallback_index: int) -> int:
    """Stable per-source seed offset for flow-spawn parameter sampling.

    The offset is derived from the distribution's stable identity
    (``dist_key`` or ``dist_index``) so reordering or adding sources does
    not shift seeds for unrelated sources sharing the same scenario seed.
    """
    dist_key = flow_dist.get("dist_key")
    if dist_key:
        return zlib.crc32(str(dist_key).encode()) % (2**31)
    dist_index = flow_dist.get("dist_index")
    if dist_index is not None:
        return int(dist_index) + 1
    return fallback_index + 1


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
# Shared by Scenario setters so each one stays a thin "validate + assign".
# Bounds documented alongside the helper that enforces them — e.g. radius
# is capped at 1.0 m because jupedsim's agent representation breaks down
# beyond that, and desired_speed at 5.0 m/s because typical pedestrian
# free-flow speeds top out around 1.5 m/s and 5 m/s is already well into
# "scenario-author typo" territory.


class CapacityError(ValueError):
    """A start area cannot hold the requested agent count.

    Raised by :meth:`Scenario.scale_agents` in ``count`` mode before any
    mutation happens, so the scenario is left untouched.
    """


def _scaled_count(value: Any, factor: float) -> int:
    return max(1, int(round(int(value) * factor)))


_CAPACITY_HINT = " Hint: switch to mode='flow' or enlarge the start area in the app."
_PLACED_COUNT_RE = re.compile(r"[Oo]nly (\d+) (?:of \d+|positions)")


def _placeable_count(exc: Exception) -> int | None:
    """Placed count reported by the placer's error message, if any."""
    match = _PLACED_COUNT_RE.search(str(exc))
    return int(match.group(1)) if match else None


def _ensure_positive_int(name: str, value: Any) -> int:
    if not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    return value


def _ensure_positive_number(name: str, value: Any) -> float:
    if not _is_number(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number, got {value!r}")
    return float(value)


def _ensure_non_negative_number(name: str, value: Any) -> float:
    if not _is_number(value) or value < 0:
        raise ValueError(f"{name} must be a non-negative number, got {value!r}")
    return float(value)


def _ensure_seed(value: Any) -> int:
    if not isinstance(value, numbers.Integral) or isinstance(value, bool):
        raise ValueError(f"seed must be an integer from 0 to {MAX_SEED}, got {value!r}")
    if not 0 <= int(value) <= MAX_SEED:
        raise ValueError(f"seed must be an integer from 0 to {MAX_SEED}, got {value!r}")
    return int(value)


def _ensure_in_half_open_range(
    name: str, value: Any, *, lo: float, hi: float, unit: str = ""
) -> float:
    """Validate ``lo < value <= hi``. Used for physical caps (radius, speed)."""
    suffix = f" {unit}" if unit else ""
    if (
        not _is_number(value)
        or value <= lo
        or value > hi
    ):
        raise ValueError(
            f"{name} must be in ({lo}, {hi}]{suffix}, got {value!r}"
        )
    return float(value)


def _normalize_polygon_coords(coordinates) -> list[list[float]]:
    """Coerce ``coordinates`` to the closed list-of-[x, y] the schema uses.

    Accepts a shapely ``Polygon`` (in which case the exterior ring is
    used and interiors are dropped — additive ops don't support holes
    on element polygons), or any iterable of length-2 (x, y) pairs.
    The ring is closed automatically if the caller forgot the duplicate
    end point.
    """
    from shapely.geometry import Polygon

    if isinstance(coordinates, Polygon):
        points = list(coordinates.exterior.coords)
    else:
        points = [tuple(p) for p in coordinates]

    if len(points) < 3:
        raise ValueError(
            f"Polygon needs at least 3 distinct points, got {len(points)}."
        )

    for i, pt in enumerate(points):
        if len(pt) != 2:
            raise ValueError(
                f"Polygon coordinate at index {i} must be (x, y), got {pt!r}."
            )

    if points[0] != points[-1]:
        points = points + [points[0]]

    return [[float(x), float(y)] for x, y in points]


def _ensure_choice(name: str, value: Any, choices: set[str]) -> str:
    if value not in choices:
        raise ValueError(
            f"{name} must be one of {sorted(choices)}, got {value!r}"
        )
    return value


def _reject_unknown_kwargs(
    name: str,
    kwargs: dict[str, Any],
    allowed: AbstractSet[str],
) -> None:
    """Raise ``TypeError`` for kwargs outside ``allowed``, suggesting matches.

    A silently-ignored typo (``radius_dist`` instead of
    ``radius_distribution``) used to write a dead key and run a
    scenario with default parameters; this surface it as a build-time
    error with a difflib suggestion.
    """
    import difflib

    unknown = sorted(set(kwargs) - allowed)
    if not unknown:
        return
    hints = []
    for key in unknown:
        suggestion = difflib.get_close_matches(key, allowed, n=1, cutoff=0.6)
        hints.append(
            f"{key!r} (did you mean {suggestion[0]!r}?)"
            if suggestion
            else repr(key)
        )
    raise TypeError(
        f"{name}() received unknown keyword arguments: {', '.join(hints)}. "
        f"Accepted: {sorted(allowed)}"
    )


# Allow-list of ``set_agent_params`` and ``add_start_area``: the profile
# fields plus the three deprecated v0* aliases (which warn separately).
_AGENT_PARAM_KEYS = frozenset({
    "radius", "radius_distribution", "radius_std",
    "desired_speed", "desired_speed_std", "desired_speed_distribution",
    "v0", "v0_std", "v0_distribution",
})
# Radius and desired speed the engine gives an agent nothing else sets.
_ENGINE_RADIUS = DEFAULT_AGENT_RADIUS
_ENGINE_DESIRED_SPEED = 1.2

# Engine ids as ``engine_ids`` writes them; error messages name the v3 id.
_ENGINE_ID_RE = re.compile(r"(?<![\w-])(?:jps-[a-z]+_\d+|profile_\d+)(?![\w-])")


def _v3_ids(text: str, data: dict) -> str:
    """``text`` with every engine id replaced by the v3 id it stands for."""
    names = {engine_id: v3_id for (_section, v3_id), engine_id in engine_ids(data).items()}
    return _ENGINE_ID_RE.sub(lambda m: names.get(m.group(0), m.group(0)), text)


@contextlib.contextmanager
def _errors_name_v3_ids(data: dict | None):
    """Rewrite engine ids to v3 ids in the message of an exception passing through."""
    try:
        yield
    except Exception as exc:
        if data is not None and exc.args and isinstance(exc.args[0], str):
            exc.args = (_v3_ids(exc.args[0], data), *exc.args[1:])
        raise


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


def _group_paths(rows) -> list[tuple[list[float], list[float]]]:
    """One ``(xs, ys)`` path per agent from ``(id, x, y)`` rows in frame order."""
    paths: dict[Any, tuple[list[float], list[float]]] = {}
    for agent_id, x, y in rows:
        xs, ys = paths.setdefault(agent_id, ([], []))
        xs.append(x)
        ys.append(y)
    return list(paths.values())


def _region_paths(trajectories, shown: list[str]) -> list[tuple[list[float], list[float]]]:
    """Agent paths of a native-engine run, the points in the ``shown`` regions only."""
    if not isinstance(trajectories, ScenarioResult) or trajectories.region_names is None:
        raise ValueError(
            "trajectories on a scenario with several regions need the ScenarioResult "
            "of a run with engine='native', which records each point's region"
        )
    table = trajectories.trajectory_dataframe().sort_values(["id", "frame"])
    table = table[table["region"].isin(shown)]
    return _group_paths(zip(table["id"], table["x"], table["y"], strict=True))


def _open_ring(coordinates) -> list[list[float]]:
    """``coordinates`` as the format's outline: ``[[x, y], ...]`` without the closing point."""
    return _normalize_polygon_coords(coordinates)[:-1]


def _profile_kwargs(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Check ``set_agent_params``-style kwargs; return them with ``v0*`` migrated."""
    _reject_unknown_kwargs(name, kwargs, _AGENT_PARAM_KEYS)
    kwargs = Scenario._migrate_speed_aliases(kwargs)
    if "radius" in kwargs:
        _ensure_in_half_open_range("radius", kwargs["radius"], lo=0, hi=1.0, unit="m")
    if kwargs.get("desired_speed") is not None:
        _ensure_in_half_open_range(
            "desired_speed", kwargs["desired_speed"], lo=0, hi=5.0, unit="m/s"
        )
    for std in ("radius_std", "desired_speed_std"):
        if kwargs.get(std) is not None:
            _ensure_non_negative_number(std, kwargs[std])
    for dist in ("radius_distribution", "desired_speed_distribution"):
        if kwargs.get(dist) is not None:
            _ensure_choice(dist, kwargs[dist], set(SAMPLED_DISTRIBUTIONS))
    return kwargs


def _sampled_value(current: dict, kwargs: dict[str, Any], field_name: str) -> dict:
    """The profile entry of ``field_name`` after applying ``kwargs`` to ``current``."""
    spec = dict(current)
    if kwargs.get(field_name) is not None:
        spec["mean"] = kwargs[field_name]
    if kwargs.get(f"{field_name}_distribution") is not None:
        spec["distribution"] = kwargs[f"{field_name}_distribution"]
    if kwargs.get(f"{field_name}_std") is not None:
        spec["std"] = kwargs[f"{field_name}_std"]
    if spec["distribution"] == "constant":
        spec.pop("std", None)
    else:
        spec.setdefault("std", 0.0)
    return spec


def _start_area_agents(data: dict, area: dict) -> int:
    """Agents a start area creates: its initial population plus its arrivals."""
    initial = area.get("initial", {})
    count = initial.get("number", 0)
    # A start area in an unknown region (a document not yet validated) holds no one.
    if "density" in initial and area["region"] in region_polygons(data):
        count = round(initial["density"] * area_of(data, area["region"], area["boundary"]))
    return count + sum(window["number"] for window in area.get("arrivals", []))


def _centroid(boundary) -> tuple[float, float]:
    return (
        sum(p[0] for p in boundary) / len(boundary),
        sum(p[1] for p in boundary) / len(boundary),
    )


# Prefix of generated ids per kind, and the sections that share the kind's
# id namespace (exits and waypoints are both targets).
_KINDS = {
    "Start area": ("start_area_", ("start_areas",)),
    "Exit": ("exit_", ("exits", "waypoints")),
    "Waypoint": ("waypoint_", ("exits", "waypoints")),
    "Zone": ("zone_", ("zones",)),
}


@dataclass(repr=False)
class Scenario:
    """A scenario in format v3, ready for inspection, editing and execution.

    ``raw`` is the v3 document and the only state the scenario keeps; every
    property and setter reads and writes it. The engine input is derived
    from it when the scenario runs.
    """

    raw: dict[str, Any]
    source_path: str | None = None

    # -- geometry ------------------------------------------------------------

    @property
    def regions(self) -> MappingProxyType[str, Any]:
        """Read-only view of ``geometry.regions``, keyed by region id."""
        return MappingProxyType({r["id"]: r for r in self.raw["geometry"]["regions"]})

    @property
    def walkable_polygon(self):
        """The walkable area of the single region as a Shapely Polygon."""
        geometry = self.raw["geometry"]
        if len(geometry["regions"]) != 1 or geometry.get("connectors"):
            raise ValueError(
                "walkable_polygon needs a scenario with exactly one region and "
                f"no connectors; this one has regions {list(self.regions)}. Use regions."
            )
        region = geometry["regions"][0]
        return Polygon(region["boundary"], region.get("holes", []))

    def _region_id(self, region: str | None) -> str:
        if region is None:
            if len(self.regions) != 1:
                raise ValueError(f"name a region; the scenario has {list(self.regions)}")
            return next(iter(self.regions))
        known = list(self.regions) + [c["id"] for c in self.raw["geometry"].get("connectors", [])]
        if region not in known:
            raise KeyError(f"Region {region!r} not found. Available: {known}")
        return region

    # -- simulation and model settings ---------------------------------------

    @property
    def model_type(self) -> str:
        """The model's JuPedSim 2.0 class name (``model.type``)."""
        return self.raw["model"]["type"]

    @model_type.setter
    def model_type(self, name: str) -> None:
        """Switch the model; parameters the new model does not know are dropped.

        A parameter the new model knows moves to the section it belongs to
        there, ``model.parameters`` or ``model.agent_defaults``.
        """
        _ensure_choice("model_type", name, set(MODEL_TYPES))
        model = self.raw["model"]
        model["type"] = name
        engine_type = ENGINE_MODEL_NAMES[name]
        present = [s for s in ("parameters", "agent_defaults") if s in model]
        values = {k: v for s in present for k, v in model.pop(s).items()}
        for key, value in values.items():
            section = model_section(engine_type, key)
            if section is not None:
                model.setdefault(section, {})[key] = value
        for section in present:
            model.setdefault(section, {})

    @property
    def seed(self) -> int:
        return self.raw["simulation"]["seed"]

    @seed.setter
    def seed(self, value: int) -> None:
        self.raw["simulation"]["seed"] = _ensure_seed(value)

    @property
    def max_simulation_time(self) -> float:
        return self.raw["simulation"]["max_time"]

    @max_simulation_time.setter
    def max_simulation_time(self, seconds: float) -> None:
        _ensure_positive_number("max_simulation_time", seconds)
        self.raw["simulation"]["max_time"] = seconds

    @property
    def sim_params(self) -> MappingProxyType[str, Any]:
        """Read-only view of ``simulation``, ``model.parameters`` and ``model.agent_defaults``.

        Change them through ``seed``, ``max_simulation_time``,
        :meth:`set_model_params` or ``raw``.
        """
        model = self.raw["model"]
        return MappingProxyType(
            {
                **self.raw["simulation"],
                **model.get("parameters", {}),
                **model.get("agent_defaults", {}),
            }
        )

    # The properties below expose read-only views over the sections of
    # ``raw``. The view itself can't be mutated (``s.exits["new"] = {...}``
    # raises ``TypeError``), so callers can't bypass the setters. The nested
    # dicts the view yields are still live and mutable.

    @property
    def start_areas(self) -> MappingProxyType[str, Any]:
        return MappingProxyType(self.raw.get("start_areas", {}))

    @property
    def exits(self) -> MappingProxyType[str, Any]:
        return MappingProxyType(self.raw.get("exits", {}))

    @property
    def waypoints(self) -> MappingProxyType[str, Any]:
        return MappingProxyType(self.raw.get("waypoints", {}))

    @property
    def zones(self) -> MappingProxyType[str, Any]:
        return MappingProxyType(self.raw.get("zones", {}))

    @property
    def routes(self) -> MappingProxyType[str, Any]:
        """Each route by id, with the ``targets`` it visits in order."""
        return MappingProxyType(self.raw.get("routes", {}))

    def to_json(self) -> str:
        """The v3 document as JSON text; :func:`save_scenario` writes it to disk.

        The default :func:`json.dumps` encoder is used with no fallback, so an
        unsupported type stuffed into ``raw`` raises ``TypeError`` rather than
        being stringified.
        """
        return json.dumps(self.raw, indent=2)

    def _total_agents(self) -> int:
        return sum(_start_area_agents(self.raw, area) for area in self.start_areas.values())

    def __repr__(self) -> str:
        # One line: the default dataclass repr would dump ``raw``.
        return (
            f"Scenario(model={self.model_type!r}, seed={self.seed}, "
            f"agents≈{self._total_agents()}, exits={len(self.exits)}, "
            f"start_areas={len(self.start_areas)}, "
            f"waypoints={len(self.waypoints)}, zones={len(self.zones)})"
        )

    def _repr_html_(self) -> str:
        """Notebook-friendly summary table (Jupyter calls this automatically)."""
        rows = [
            ("Source", self.source_path or "(in-memory)"),
            ("Model", self.model_type),
            ("Seed", self.seed),
            ("Max time", f"{self.max_simulation_time}s"),
            ("Exits", len(self.exits)),
            ("Start areas", len(self.start_areas)),
            ("Waypoints", len(self.waypoints)),
            ("Zones", len(self.zones)),
            ("Routes", len(self.routes)),
            ("Agents", f"~{self._total_agents()}"),
        ]
        body = "".join(
            f"<tr><th style='text-align:left;padding-right:1em'>{k}</th>"
            f"<td>{v}</td></tr>"
            for k, v in rows
        )
        return (
            "<table style='border-collapse:collapse'>"
            "<caption style='text-align:left;font-weight:bold'>Scenario</caption>"
            f"{body}</table>"
        )

    def summary(self) -> str:
        lines = [
            f"Scenario: {self.source_path or '(in-memory)'}",
            f"  Model:         {self.model_type}",
            f"  Seed:          {self.seed}",
            f"  Max time:      {self.max_simulation_time}s",
            f"  Exits:         {len(self.exits)}",
            f"  Start areas:   {len(self.start_areas)}",
            f"  Waypoints:     {len(self.waypoints)}",
            f"  Zones:         {len(self.zones)}",
            f"  Routes:        {len(self.routes)}",
            f"  Agents:        ~{self._total_agents()}",
        ]
        for entry in self.list_start_areas():
            windows = len(self.start_areas[entry["id"]].get("arrivals", []))
            tag = f" ({windows} arrival window{'s' if windows != 1 else ''})" if windows else ""
            lines.append(f"    {entry['id']}: {entry['agents']} agents{tag}")
        for route_id, route in self.routes.items():
            lines.append(f"    {route_id}: {' -> '.join(route['targets'])}")
        return "\n".join(lines)

    def plot(self, ax=None, *, region: str | None = None, show_routes: bool = True,
             trajectories=None, show_trajectories: bool | None = None):
        """Plot the scenario geometry with start areas, exits, zones and waypoints labelled by id.

        When ``show_routes`` is true (default) and the scenario defines
        routes, curved arrows connect each route's start areas and targets
        in order.

        Pass ``trajectories`` — a :class:`ScenarioResult` from a completed run,
        or an object with a ``data`` table of ``id``, ``frame``, ``x``, ``y``
        (such as a ``pedpy.TrajectoryData``) — to overlay the agent paths on
        the geometry::

            result = run_scenario(scenario, seed=42)
            scenario.plot(trajectories=result)

        ``show_trajectories`` forces the overlay on/off; left at ``None`` it is
        drawn whenever ``trajectories`` is given.

        ``region`` draws one region or connector (its horizontal projection)
        with the elements that lie in it. A scenario with several floor
        regions draws one panel per floor, each connector on the panel of the
        floor it starts from; trajectories are split by region, so they must
        come from a run on the native engine.

        Returns the matplotlib Axes so callers can further customise the
        figure; a list of Axes, one per floor, when there are several panels.
        """
        import matplotlib.pyplot as plt

        if show_trajectories and trajectories is None:
            raise ValueError(
                "show_trajectories=True requires a trajectories= argument"
            )
        panels = self._plot_panels(region)
        if len(panels) == 1:
            if ax is None:
                _, ax = plt.subplots(figsize=(12, 7), constrained_layout=True)
            self._plot_panel(ax, *panels[0], show_routes, trajectories, show_trajectories)
            return ax
        if ax is not None:
            raise ValueError(
                f"the scenario has floor regions {list(self.regions)}; "
                "pass region= to draw one of them on ax"
            )
        _, axes = plt.subplots(
            1, len(panels), figsize=(7 * len(panels), 7), constrained_layout=True
        )
        for panel_ax, panel in zip(axes, panels, strict=True):
            self._plot_panel(panel_ax, *panel, show_routes, trajectories, show_trajectories)
        return list(axes)

    def _single_region(self) -> bool:
        return len(self.regions) == 1 and not self.raw["geometry"].get("connectors")

    def _plot_panels(self, region: str | None) -> list[tuple[str | None, list[str]]]:
        """Each panel's region named in its title (``None`` for the only one) and
        the regions and connectors it draws."""
        if region is not None:
            name = self._region_id(region)
            return [(name, [name])]
        if self._single_region():
            return [(None, list(self.regions))]
        connectors = self.raw["geometry"].get("connectors", [])
        return [
            (floor, [floor, *(c["id"] for c in connectors if c["from"] == floor)])
            for floor in self.regions
        ]

    def _plot_panel(self, ax, titled: str | None, shown: list[str], show_routes: bool,
                    trajectories, show_trajectories: bool | None) -> None:
        from matplotlib.patches import Polygon as MplPolygon

        # Walkable area (exterior + interior holes as walls)
        polygons = region_polygons(self.raw)
        for name in shown:
            self._plot_walkable(ax, polygons[name])

        palette = {
            "start_area": "#2563EB",
            "exit": "#DC2626",
            "zone": "#059669",
            "waypoint": "#D97706",
        }

        def _plot_element(boundary, color, label, alpha=0.35):
            poly = MplPolygon(boundary, closed=True, facecolor=color,
                              edgecolor=color, alpha=alpha, linewidth=1.5, zorder=2)
            ax.add_patch(poly)
            cx, cy = _centroid(boundary)
            ax.text(cx, cy, label, ha="center", va="center",
                    fontsize=8, fontweight="bold", color=color, zorder=3)

        start_areas = [e for e in self.list_start_areas()
                       if self.start_areas[e["id"]]["region"] in shown]
        for entry in start_areas:
            area = self.start_areas[entry["id"]]
            _plot_element(area["boundary"], palette["start_area"],
                          f"{entry['id']}\n({entry['agents']} ag)")

        exits = self._areas_in("exits", shown)
        for exit_id, area in exits:
            _plot_element(area["boundary"], palette["exit"], exit_id, alpha=0.5)

        zones = {k: z for k, z in self.zones.items() if z["region"] in shown}
        for zone_id, zone in zones.items():
            boundary = zone.get("boundary") or list(polygons[zone["region"]].exterior.coords)[:-1]
            _plot_element(boundary, palette["zone"],
                          f"{zone_id}\n(sf={zone['speed_factor']})", alpha=0.25)

        waits = {e["id"]: e["waiting_time"] for e in self.list_waypoints()}
        waypoints = self._areas_in("waypoints", shown)
        for waypoint_id, area in waypoints:
            _plot_element(area["boundary"], palette["waypoint"],
                          f"{waypoint_id}\n(w={waits[waypoint_id]}s)", alpha=0.3)

        route_paths = self._route_paths(shown) if show_routes else []
        if titled is not None:
            # A route that leaves the panel keeps only its arrows inside it.
            route_paths = [points for points in route_paths if len(points) > 1]
        draw_routes = bool(route_paths)

        # Legend
        from matplotlib.artist import Artist
        from matplotlib.lines import Line2D
        from matplotlib.patches import Patch
        handles: list[Artist] = []
        if start_areas:
            handles.append(Patch(facecolor=palette["start_area"], alpha=0.35, label="Start area"))
        if exits:
            handles.append(Patch(facecolor=palette["exit"], alpha=0.5, label="Exit"))
        if zones:
            handles.append(Patch(facecolor=palette["zone"], alpha=0.25, label="Zone"))
        if waypoints:
            handles.append(Patch(facecolor=palette["waypoint"], alpha=0.3, label="Waypoint"))
        if draw_routes:
            handles.append(Line2D([], [], color="#7C3AED", linewidth=1.5, label="Route"))
        if handles:
            ax.legend(handles=handles, loc="best", frameon=False, fontsize=9)

        if draw_routes:
            self._plot_routes(ax, route_paths)

        if trajectories is not None and (
            show_trajectories or show_trajectories is None
        ):
            self._plot_trajectories(ax, trajectories, None if self._single_region() else shown)

        title = f"Scenario: {self.source_path or '(in-memory)'}"
        ax.set_aspect("equal")
        ax.set_xlabel("x [m]")
        ax.set_ylabel("y [m]")
        ax.set_title(title if titled is None else f"{title}, region {titled}", pad=10)
        ax.grid(True, linestyle="--", linewidth=0.5, alpha=0.3)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    def _areas_in(self, section: str, shown: list[str]) -> list[tuple[str, dict]]:
        """``(target id, area)`` of every area of the section's targets in ``shown``."""
        return [
            (name, area)
            for name, target in self.raw.get(section, {}).items()
            for area in target["areas"]
            if area["region"] in shown
        ]

    @staticmethod
    def _plot_walkable(ax, walkable) -> None:
        from matplotlib.patches import PathPatch
        from matplotlib.path import Path as MplPath

        exterior_coords = list(walkable.exterior.coords)
        codes = [MplPath.MOVETO] + [MplPath.LINETO] * (len(exterior_coords) - 2) + [MplPath.CLOSEPOLY]
        verts = list(exterior_coords)

        for interior in walkable.interiors:
            hole_coords = list(interior.coords)
            codes += [MplPath.MOVETO] + [MplPath.LINETO] * (len(hole_coords) - 2) + [MplPath.CLOSEPOLY]
            verts += list(hole_coords)

        path = MplPath(verts, codes)
        patch = PathPatch(path, facecolor="#f0f0ec", edgecolor="#3a3a3a",
                          linewidth=1.5, alpha=0.5, zorder=0)
        ax.add_patch(patch)

        # Draw wall outlines explicitly
        wx, wy = walkable.exterior.xy
        ax.plot(wx, wy, color="#3a3a3a", linewidth=1.5, zorder=1)
        for interior in walkable.interiors:
            ix, iy = interior.xy
            ax.plot(ix, iy, color="#3a3a3a", linewidth=1.5, zorder=1)

    def _element_centroids(self, shown: list[str]) -> dict[tuple[str, str], tuple[float, float]]:
        """Centroid of every start area and target in ``shown``, keyed by ``(section, id)``."""
        centroids = {
            ("start_areas", area_id): _centroid(area["boundary"])
            for area_id, area in self.start_areas.items()
            if area["region"] in shown
        }
        for section in ("exits", "waypoints"):
            points: dict[str, list] = {}
            for target_id, area in self._areas_in(section, shown):
                points.setdefault(target_id, []).extend(area["boundary"])
            centroids.update({(section, k): _centroid(v) for k, v in points.items()})
        return centroids

    def _route_paths(self, shown: list[str]) -> list[list[tuple[float, float]]]:
        """Points of each drawn route: a start area that uses it, then its targets,
        those in ``shown`` only."""
        centroids = self._element_centroids(shown)
        paths = []
        for route_id, route in self.routes.items():
            targets = [
                centroids.get(("exits", t)) or centroids.get(("waypoints", t))
                for t in route["targets"]
            ]
            starts: list[tuple[float, float] | None] = [
                centroids[("start_areas", area_id)]
                for area_id, area in self.start_areas.items()
                if any(item["route"] == route_id for item in area.get("routes", []))
                and ("start_areas", area_id) in centroids
            ]
            for start in starts or [None]:
                paths.append([p for p in [start, *targets] if p is not None])
        return paths

    def _plot_routes(self, ax, paths) -> None:
        for points in paths:
            for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
                ax.annotate(
                    "",
                    xy=(x1, y1),
                    xytext=(x0, y0),
                    arrowprops=dict(
                        arrowstyle="-|>",
                        color="#7C3AED",
                        connectionstyle="arc3,rad=0.2",
                        linewidth=1.5,
                        alpha=0.8,
                    ),
                    zorder=4,
                )

    def _plot_trajectories(self, ax, trajectories, shown: list[str] | None) -> None:
        # Thin, faint lines keep dense bundles legible over the labelled plan.
        if shown is not None:
            paths = _region_paths(trajectories, shown)
        elif isinstance(trajectories, ScenarioResult):
            paths = trajectories._agent_paths()
        else:
            data = trajectories.data.sort_values(["id", "frame"])
            paths = _group_paths(zip(data["id"], data["x"], data["y"], strict=True))
        for xs, ys in paths:
            ax.plot(xs, ys, color="#1f77b4", linewidth=0.4, alpha=0.3)

    # -- resolver helpers (private) -----------------------------------------

    @staticmethod
    def _resolve_key(
        kind: Literal["Start area", "Exit", "Zone", "Waypoint"],
        bucket: MappingProxyType[str, Any] | dict[str, Any],
        id_or_index: int | str,
    ) -> str:
        """Shared int-or-string resolver for the collection lookups."""
        if isinstance(id_or_index, int):
            keys = list(bucket.keys())
            if id_or_index < 0 or id_or_index >= len(keys):
                raise IndexError(
                    f"{kind} index {id_or_index} out of range. "
                    f"Available indices: 0..{len(keys) - 1}"
                )
            return keys[id_or_index]
        if id_or_index not in bucket:
            raise KeyError(
                f"{kind} {id_or_index!r} not found. "
                f"Available: {list(bucket.keys())}"
            )
        return id_or_index

    def _resolve_start_area_id(self, id_or_index: int | str) -> str:
        return self._resolve_key("Start area", self.start_areas, id_or_index)

    def _resolve_exit_id(self, id_or_index: int | str) -> str:
        return self._resolve_key("Exit", self.exits, id_or_index)

    def _resolve_zone_id(self, id_or_index: int | str) -> str:
        return self._resolve_key("Zone", self.zones, id_or_index)

    def _resolve_waypoint_id(self, id_or_index: int | str) -> str:
        return self._resolve_key("Waypoint", self.waypoints, id_or_index)

    # -- additive ops --------------------------------------------------------
    # Each ``add_*`` returns the assigned id; each ``remove_*`` pops by id or
    # index. Ids are generated as ``start_area_{n}``, ``exit_{n}``,
    # ``waypoint_{n}`` and ``zone_{n}`` when not given. ``region`` defaults
    # to the scenario's only region.

    def add_start_area(
        self,
        coordinates,
        *,
        key: str | None = None,
        region: str | None = None,
        number: int = 10,
        **agent_params,
    ) -> str:
        """Add a start area with ``number`` agents at time zero. Returns its id.

        ``coordinates`` accepts a shapely ``Polygon`` or any iterable of
        ``(x, y)`` pairs. Extra keyword arguments are those of
        :meth:`set_agent_params` and set the area's radius and speed.
        """
        boundary = _open_ring(coordinates)
        _ensure_positive_int("number", number)
        agent_params = _profile_kwargs("add_start_area", agent_params)
        region_id = self._region_id(region)
        area_id = self._allocate_id("Start area", key)
        self.raw.setdefault("start_areas", {})[area_id] = {
            "region": region_id,
            "boundary": boundary,
            "initial": {"number": number},
        }
        if agent_params:
            self._apply_profile_kwargs(area_id, agent_params)
        return area_id

    def add_exit(
        self,
        coordinates,
        *,
        key: str | None = None,
        region: str | None = None,
        max_throughput: float = 0.0,
    ) -> str:
        """Add an exit with one area. Returns its id. ``max_throughput`` 0 means no limit."""
        boundary = _open_ring(coordinates)
        _ensure_non_negative_number("max_throughput", max_throughput)
        region_id = self._region_id(region)
        exit_id = self._allocate_id("Exit", key)
        target: dict[str, Any] = {"areas": [{"region": region_id, "boundary": boundary}]}
        if max_throughput > 0:
            target["max_throughput"] = max_throughput
        self.raw.setdefault("exits", {})[exit_id] = target
        return exit_id

    def add_zone(
        self,
        coordinates,
        *,
        key: str | None = None,
        region: str | None = None,
        speed_factor: float = 1.0,
    ) -> str:
        """Add a speed-modifier zone. Returns its id."""
        boundary = _open_ring(coordinates)
        _ensure_positive_number("speed_factor", speed_factor)
        region_id = self._region_id(region)
        zone_id = self._allocate_id("Zone", key)
        self.raw.setdefault("zones", {})[zone_id] = {
            "region": region_id,
            "boundary": boundary,
            "speed_factor": speed_factor,
        }
        return zone_id

    def add_waypoint(
        self,
        coordinates,
        *,
        key: str | None = None,
        region: str | None = None,
        waiting_time: float = 0.0,
    ) -> str:
        """Add a waypoint with one area. Returns its id.

        A waypoint is visited only by the routes that name it.
        """
        boundary = _open_ring(coordinates)
        _ensure_non_negative_number("waiting_time", waiting_time)
        region_id = self._region_id(region)
        waypoint_id = self._allocate_id("Waypoint", key)
        waypoint: dict[str, Any] = {"areas": [{"region": region_id, "boundary": boundary}]}
        if waiting_time > 0:
            waypoint["waiting_time"] = {"distribution": "constant", "mean": waiting_time}
        self.raw.setdefault("waypoints", {})[waypoint_id] = waypoint
        return waypoint_id

    def remove_start_area(self, key: int | str) -> None:
        key = self._resolve_start_area_id(key)
        self.raw["start_areas"].pop(key)

    def remove_exit(self, key: int | str) -> None:
        key = self._resolve_exit_id(key)
        self._refuse_if_routed(key)
        self.raw["exits"].pop(key)

    def remove_zone(self, key: int | str) -> None:
        key = self._resolve_zone_id(key)
        self.raw["zones"].pop(key)

    def remove_waypoint(self, key: int | str) -> None:
        key = self._resolve_waypoint_id(key)
        self._refuse_if_routed(key)
        self.raw["waypoints"].pop(key)

    def _refuse_if_routed(self, target_id: str) -> None:
        users = [rid for rid, route in self.routes.items() if target_id in route["targets"]]
        if users:
            raise ValueError(f"{target_id!r} is a target of routes {users}; change them first")

    def _allocate_id(self, kind: str, requested: str | None) -> str:
        """Return a free id for an element of ``kind`` within its namespace."""
        prefix, namespace = _KINDS[kind]
        taken = {key for section in namespace for key in self.raw.get(section, {})}
        if requested is not None:
            if requested in taken:
                raise ValueError(
                    f"id {requested!r} already exists in {' or '.join(namespace)}; "
                    "remove it first or pick another id."
                )
            return requested
        used = [int(k[len(prefix):]) for k in taken if k.startswith(prefix) and k[len(prefix):].isdigit()]
        return f"{prefix}{max(used) + 1 if used else 0}"

    # -- discovery methods ---------------------------------------------------

    def list_start_areas(self) -> list[dict]:
        """Return a list of ``{"index", "id", "agents", "arrivals"}`` dicts.

        ``agents`` counts the initial population and all arrivals;
        ``arrivals`` is true when the area has arrival windows.
        """
        return [
            {
                "index": i,
                "id": area_id,
                "agents": _start_area_agents(self.raw, area),
                "arrivals": bool(area.get("arrivals")),
            }
            for i, (area_id, area) in enumerate(self.start_areas.items())
        ]

    def list_zones(self) -> list[dict]:
        """Return a list of ``{"index", "id", "speed_factor"}`` dicts."""
        return [
            {"index": i, "id": zid, "speed_factor": z["speed_factor"]}
            for i, (zid, z) in enumerate(self.zones.items())
        ]

    def list_waypoints(self) -> list[dict]:
        """Return a list of ``{"index", "id", "waiting_time"}`` dicts (mean waiting time)."""
        return [
            {"index": i, "id": wid, "waiting_time": w.get("waiting_time", {}).get("mean", 0.0)}
            for i, (wid, w) in enumerate(self.waypoints.items())
        ]

    # -- copy ----------------------------------------------------------------

    def copy(self) -> Scenario:
        """Return an independent deep copy of this scenario, ``editor`` included.

        Used internally by ``run_sweep`` to isolate per-trial scenarios.
        For a copy with one or two fields changed, copy first then assign::

            clone = base.copy()
            clone.seed = 99
            clone.max_simulation_time = 60
        """
        import copy

        return copy.deepcopy(self)

    # -- setters -------------------------------------------------------------

    def set_initial_count(self, start_area_id: int | str, count: int) -> None:
        """Start ``start_area_id`` with ``count`` agents; replaces a density."""
        area_id = self._resolve_start_area_id(start_area_id)
        _ensure_positive_int("count", count)
        self.start_areas[area_id]["initial"] = {"number": count}

    def set_arrivals(self, start_area_id: int | str, windows: list[dict]) -> None:
        """Replace the arrival windows of a start area; ``initial`` is left untouched.

        Each window is ``{"start", "end", "number"}`` with an optional
        ``"strict"``; windows are half-open, ``[start, end)``, and must not
        overlap.
        """
        import copy

        area_id = self._resolve_start_area_id(start_area_id)
        if not isinstance(windows, list) or not windows:
            raise ValueError("windows must be a non-empty list of arrival windows")
        check_arrivals(windows, f"start_areas.{area_id}.arrivals", self.max_simulation_time)
        ordered = sorted(copy.deepcopy(windows), key=lambda w: (w["start"], w["end"]))
        self.start_areas[area_id]["arrivals"] = ordered

    def set_model_params(self, **kwargs) -> None:
        """Set parameters of the current model by their v3 names.

        Per-agent fields (for example ``time_gap``) go to
        ``model.agent_defaults``, model-level parameters (for example
        ``strength_neighbor_repulsion`` of
        ``CollisionFreeSpeedModelTordeux2016``) to ``model.parameters``.
        """
        engine_type = ENGINE_MODEL_NAMES[self.model_type]
        _reject_unknown_kwargs("set_model_params", kwargs, frozenset(model_keys(engine_type)))
        for key, value in kwargs.items():
            if not _is_number(value) or value < 0:
                raise ValueError(f"model parameter {key!r} must be a non-negative number, got {value!r}")
        per_agent = PER_AGENT_FIELDS.get(engine_type, {})
        model = self.raw["model"]
        for key, value in kwargs.items():
            section = "agent_defaults" if key in per_agent else "parameters"
            model.setdefault(section, {})[key] = value.item() if isinstance(value, np.generic) else value
        self._warn_precedence(kwargs)

    def overriding_areas(self, field: str) -> list[str]:
        """Ids of start areas whose profiles set ``field``, overriding ``model.agent_defaults``."""
        profiles = self.raw.get("agent_profiles", {})
        return [
            area_id
            for area_id, area in self.start_areas.items()
            if any(field in profiles.get(item["profile"], {}) for item in area.get("profiles", []))
        ]

    def _precedence_warnings(self, keys) -> dict[str, str]:
        """Warning per changed agent default that overriding start areas ignore."""
        per_agent = PER_AGENT_FIELDS.get(ENGINE_MODEL_NAMES[self.model_type], {})
        messages = {}
        for key in keys:
            labels = self.overriding_areas(key) if key in per_agent else []
            if labels:
                messages[key] = precedence_warning(f"model.agent_defaults.{key}", key, labels)
        return messages

    def _warn_precedence(self, keys) -> None:
        messages = self._precedence_warnings(keys)
        deferred = _deferred_precedence.get()
        if deferred is not None:
            for key, message in messages.items():
                deferred.setdefault(key, message)
            return
        for message in messages.values():
            logger.warning(message)

    def set_agent_params(self, start_area_id: int | str, **kwargs) -> None:
        """Set radius and desired speed of the agents of one start area.

        Supported keys: ``radius``, ``radius_distribution``, ``radius_std``,
        ``desired_speed``, ``desired_speed_distribution``,
        ``desired_speed_std``. The values go to the start area's own profile;
        a profile shared with other start areas is copied first, and an area
        without a profile gets one. Only the fields named are written, so the
        others keep following ``model.agent_defaults``; where that lacks
        radius or desired speed, the value the area used so far is added
        there. A call without arguments changes nothing. An area that mixes several profiles is
        refused.

        ``v0``, ``v0_std``, and ``v0_distribution`` are accepted as
        deprecated aliases for the ``desired_speed*`` keys and emit a
        ``DeprecationWarning``.
        """
        area_id = self._resolve_start_area_id(start_area_id)
        kwargs = _profile_kwargs("set_agent_params", kwargs)
        self._apply_profile_kwargs(area_id, kwargs)

    def _apply_profile_kwargs(self, area_id: str, kwargs: dict[str, Any]) -> None:
        named = [f for f in PROFILE_FIELDS if any(key.startswith(f) for key in kwargs)]
        if not named:
            return
        profile = self._own_profile(area_id)
        defaults = self._default_profile()
        for field_name in named:
            current = profile.get(field_name, defaults[field_name])
            profile[field_name] = _sampled_value(current, kwargs, field_name)

    def _own_profile(self, area_id: str) -> dict:
        """The profile only ``area_id`` uses, created or copied as needed."""
        import copy

        area = self.start_areas[area_id]
        items = area.get("profiles", [])
        if len(items) > 1:
            raise PopulationMixError(
                f"{area_id}: radius and desired speed come from its {len(items)} "
                "profiles; edit raw['agent_profiles'] to change them"
            )
        profiles = self.raw.setdefault("agent_profiles", {})
        current = profiles[items[0]["profile"]] if items else self._fallback_profile()
        if items and not self._profile_shared(items[0]["profile"], area_id):
            return current
        profile_id = self._free_profile_id(area_id)
        profiles[profile_id] = copy.deepcopy(current)
        area["profiles"] = [{"profile": profile_id, "share": 1.0}]
        return profiles[profile_id]

    def _profile_shared(self, profile_id: str, area_id: str) -> bool:
        return any(
            item["profile"] == profile_id
            for other_id, other in self.start_areas.items()
            if other_id != area_id
            for item in other.get("profiles", [])
        )

    def _default_profile(self) -> dict:
        """Radius and speed the engine gives an area without a profile."""
        defaults = self.raw["model"].get("agent_defaults", {})
        return {
            "radius": {"distribution": "constant", "mean": defaults.get("radius", _ENGINE_RADIUS)},
            "desired_speed": {
                "distribution": "constant",
                "mean": defaults.get("desired_speed", _ENGINE_DESIRED_SPEED),
            },
        }

    def _fallback_profile(self) -> dict:
        """An empty profile for an area that has none.

        The engine fallbacks the area used so far are written to
        ``agent_defaults`` where it lacks them, so the new profile leaves
        them out and later changes there still apply.
        """
        defaults = self.raw["model"].setdefault("agent_defaults", {})
        for name, spec in self._default_profile().items():
            defaults.setdefault(name, spec["mean"])
        return {}

    def _free_profile_id(self, area_id: str) -> str:
        profiles = self.raw.get("agent_profiles", {})
        candidates = itertools.chain([area_id], (f"{area_id}_{n}" for n in itertools.count(1)))
        return next(c for c in candidates if c not in profiles)

    @staticmethod
    def _migrate_speed_aliases(kwargs: dict[str, Any]) -> dict[str, Any]:
        """Translate deprecated ``v0*`` kwargs onto their ``desired_speed*`` keys.

        Returns a new dict so the caller's kwargs aren't mutated. Raises
        ``TypeError`` if the user passes both spellings with different
        values — silent precedence would lose data.
        """
        aliases = {
            "v0": "desired_speed",
            "v0_std": "desired_speed_std",
            "v0_distribution": "desired_speed_distribution",
        }
        migrated = dict(kwargs)
        for old, new in aliases.items():
            if old not in migrated:
                continue
            warnings.warn(
                f"{old!r} is deprecated; use {new!r} instead.",
                DeprecationWarning,
                stacklevel=4,
            )
            value = migrated.pop(old)
            if new in migrated and migrated[new] != value:
                raise TypeError(
                    f"Got conflicting values for {new!r} (={migrated[new]!r}) "
                    f"and deprecated alias {old!r} (={value!r}); pass only {new!r}."
                )
            migrated.setdefault(new, value)
        return migrated

    def scale_agents(self, factor: float, *, mode: str = "count") -> None:
        """Multiply the agent population by ``factor`` in place.

        ``mode="count"`` multiplies every start area's ``initial.number``
        and the ``number`` of every arrival window by ``factor`` (rounded,
        at least 1). Before mutating, every start area without arrivals is
        checked against the app's capacity rule
        (:mod:`jupedsim_scenarios.capacity`) and, where its count would
        change, the real placer is dry-run with the scenario's own seed; if
        any start area would overflow or cannot place the scaled count,
        :class:`CapacityError` is raised and nothing is changed. The dry
        run is seed-specific: a count that fits with ``self.seed`` may not
        fit with another seed. :func:`run_local` applies it once for the
        base seed, so a per-seed placement failure is still possible and is
        recorded as a failed trial. An initial population given as a
        density already follows its area and is left untouched.

        ``mode="flow"`` applies only to start areas with arrivals: every
        window's ``number`` is multiplied by ``factor`` and the windows are
        stretched by the same factor from the first window's start, so the
        arrival rate is unchanged; the initial population is left
        untouched. A scenario with a start area without arrivals is refused
        with ``ValueError``.
        """
        _ensure_positive_number("factor", factor)
        _ensure_choice("mode", mode, {"count", "flow"})
        if mode == "flow":
            self._scale_agents_flow(factor)
            return
        self._scale_agents_count(factor)

    def _static_counts(self, factor: float) -> list[tuple[str, int, int]]:
        """``(id, current, scaled)`` of every start area with a count and no arrivals."""
        return [
            (area_id, area["initial"]["number"], _scaled_count(area["initial"]["number"], factor))
            for area_id, area in self.start_areas.items()
            if "number" in area.get("initial", {}) and not area.get("arrivals")
        ]

    def _scale_agents_count(self, factor: float) -> None:
        static = self._static_counts(factor)
        overflow = []
        for area_id, _current, requested in static:
            limit = max_agents_for_start_area(self, area_id)
            if requested > limit:
                overflow.append(f"{area_id!r}: requested {requested}, max {limit}")
        if overflow:
            raise CapacityError(
                "Scaled agent count exceeds start-area capacity for "
                + "; ".join(overflow)
                + "."
                + _CAPACITY_HINT
            )
        unplaceable = self._dry_run_static_placements(static)
        if unplaceable:
            raise CapacityError(
                "Scaled agent count does not fit the start area for "
                + "; ".join(unplaceable)
                + "."
                + _CAPACITY_HINT
            )
        for area in self.start_areas.values():
            initial = area.get("initial", {})
            if "number" in initial:
                initial["number"] = _scaled_count(initial["number"], factor)
            for window in area.get("arrivals", []):
                window["number"] = _scaled_count(window["number"], factor)

    def _dry_run_static_placements(self, static: list[tuple[str, int, int]]) -> list[str]:
        """Run the real placer for each static start area whose count changes."""
        changed = [(a, requested) for a, current, requested in static if requested != current]
        if not changed:
            return []
        engine, walkable_wkt = to_engine_input(self.raw)
        ids = engine_ids(self.raw)
        walkable = wkt.loads(walkable_wkt)
        failures = []
        for area_id, requested in changed:
            try:
                dry_run_static_placement(
                    engine, walkable, ids["start_areas", area_id], requested, self.seed
                )
            except Exception as exc:
                placed = _placeable_count(exc)
                detail = f"fits {placed}" if placed is not None else _v3_ids(str(exc), self.raw)
                failures.append(f"{area_id!r}: requested {requested}, {detail} with this seed")
        return failures

    def _scale_agents_flow(self, factor: float) -> None:
        static = [a for a, area in self.start_areas.items() if not area.get("arrivals")]
        if static:
            raise ValueError(
                f"mode='flow' needs arrivals on every start area; without: {static}. "
                "Add arrivals with set_arrivals() or use mode='count'."
            )
        for area in self.start_areas.values():
            windows = sorted(area["arrivals"], key=lambda w: (w["start"], w["end"]))
            origin = windows[0]["start"]
            for window in windows:
                window["number"] = _scaled_count(window["number"], factor)
                window["start"] = origin + (window["start"] - origin) * factor
                window["end"] = origin + (window["end"] - origin) * factor
            area["arrivals"] = windows

    def set_zone_speed_factor(self, zone_id: int | str, factor: float) -> None:
        """Set the speed factor for a zone."""
        zone_id = self._resolve_zone_id(zone_id)
        _ensure_positive_number("factor", factor)
        self.zones[zone_id]["speed_factor"] = factor

    def set_waypoint_waiting_time(self, waypoint_id: int | str, waiting_time: float) -> None:
        """Set the mean waiting time at a waypoint; 0 removes the wait."""
        waypoint_id = self._resolve_waypoint_id(waypoint_id)
        _ensure_non_negative_number("waiting_time", waiting_time)
        waypoint = self.waypoints[waypoint_id]
        if waiting_time == 0:
            waypoint.pop("waiting_time", None)
            return
        if "max_throughput" in waypoint:
            raise ValueError(
                f"waypoint {waypoint_id!r} has a max_throughput; a waypoint has a "
                "waiting time or a throughput limit, not both"
            )
        wait = waypoint.setdefault("waiting_time", {"distribution": "constant"})
        wait["mean"] = waiting_time


def _all_regions(loader, agent_ids: dict[int, int]):
    """Records of all regions with run-local ids, ordered by frame and id.

    JuPedSim's loader reads one region at a time and without ``z``, so
    the whole table is read from its dataset.
    """
    data = loader._trajectory[:]
    jps_ids = np.array(sorted(agent_ids), dtype=data["id"].dtype)
    local_ids = np.array([agent_ids[int(i)] for i in jps_ids], dtype=jps_ids.dtype)
    data["id"] = local_ids[np.searchsorted(jps_ids, data["id"])]
    return np.sort(data, order=["frame", "id"])


@dataclass
class ScenarioResult:
    """Results from running a scenario."""

    metrics: dict[str, Any]
    trajectory_file: str | None = None
    # Set by the native engine: JuPedSim agent id -> run-local id, and
    # JuPedSim region id -> v3 region id. Its table covers all regions.
    agent_ids: dict[int, int] | None = None
    region_names: dict[int, str] | None = None

    @property
    def success(self) -> bool:
        return self.metrics.get("success", False)

    @property
    def evacuation_time(self) -> float:
        return self.metrics.get("evacuation_time", 0.0)

    @property
    def total_agents(self) -> int:
        return self.metrics.get("total_agents", 0)

    @property
    def agents_evacuated(self) -> int:
        return self.metrics.get("agents_evacuated", 0)

    @property
    def agents_remaining(self) -> int:
        return self.metrics.get("agents_remaining", 0)

    @property
    def arrivals_not_created(self) -> int:
        """Declared arrivals the run did not create before it ended."""
        return self.metrics.get("arrivals_not_created", 0)

    @property
    def frame_rate(self) -> float:
        """Trajectory frame rate (Hz), computed from the writer stride and dt
        at simulation time. KeyError if the metrics dict doesn't have it —
        that's a runner bug, not something to paper over with a default.
        """
        return self.metrics["frame_rate"]

    @property
    def dt(self) -> float:
        """Simulation timestep in seconds, as reported by jupedsim."""
        return self.metrics["dt"]

    @property
    def seed(self) -> int:
        """Random seed used for this run."""
        return self.metrics.get("seed", 0)

    @property
    def walkable_polygon(self):
        """Walkable area as a Shapely Polygon."""
        return self.metrics.get("walkable_polygon")

    def _load_trajectory(self):
        """Structured array of the run's trajectory records (frame, id, x, y)."""
        if not self.trajectory_file or not os.path.exists(self.trajectory_file):
            raise FileNotFoundError("No trajectory file available")

        with jps.Hdf5TrajectoryLoader(pathlib.Path(self.trajectory_file)) as loader:
            if self.agent_ids is not None:
                return _all_regions(loader, self.agent_ids)
            region_id = loader.load_region_ids()[0]
            return loader.load_region_trajectory(region_id)["frame"]["data"]

    def trajectory_dataframe(self):
        """Load trajectory data into a pandas DataFrame.

        Columns: frame, id, x, y; on the native engine also z and region
        (the v3 region id), for all regions, with run-local agent ids.
        """
        import pandas as pd

        data = self._load_trajectory()
        if self.region_names is None:
            return pd.DataFrame({name: data[name] for name in ("frame", "id", "x", "y")})
        table = pd.DataFrame({name: data[name] for name in ("frame", "id", "x", "y", "z")})
        table["region"] = pd.Series(data["region_id"]).map(self.region_names)
        return table

    def _agent_paths(self) -> list[tuple[list[float], list[float]]]:
        """One ``(xs, ys)`` path per agent, in frame order."""
        data = np.sort(self._load_trajectory(), order=["id", "frame"])
        rows = zip(data["id"].tolist(), data["x"].tolist(), data["y"].tolist(), strict=True)
        return _group_paths(rows)

    def visualise(
        self,
        *,
        every_nth_frame: int | None = None,
        width: int = 800,
        height: int = 800,
        radius: float = 0.2,
        title_note: str = "",
        save_path: str | pathlib.Path | None = None,
    ):
        """Interactive plotly playback of the trajectory.

        Thin wrapper around jupedsim's own notebook animation
        (:func:`jupedsim.internal.notebook_utils.animate`): agents are drawn
        as circles coloured by speed, with orientation arrows, a play button
        and a time slider. Returns a ``plotly.graph_objects.Figure`` that
        renders inline in Jupyter with no extra steps — just
        ``result.visualise()`` as the last line of a cell.

        Trajectory, frame rate and geometry are read straight from the run's
        trajectory file. ``radius`` is the drawn agent radius in metres.

        ``every_nth_frame`` subsamples frames so long runs stay light. Left at
        ``None`` (the default) it is chosen automatically so the animation
        lands near :data:`_TARGET_ANIMATION_FRAMES` frames: short runs play
        every frame, huge runs are thinned to stay responsive. Pass an
        explicit positive integer to override.

        If ``save_path`` is given the figure is written to disk: ``.html``
        produces a self-contained, interactive page; any other suffix is
        passed to plotly's static image export.
        """
        from jupedsim.internal.notebook_utils import animate, read_hdf5_file

        if not self.trajectory_file or not os.path.exists(self.trajectory_file):
            raise FileNotFoundError("No trajectory file available")

        traj, area = read_hdf5_file(self.trajectory_file)

        if every_nth_frame is None:
            n_frames = int(traj.data["frame"].nunique())
            every_nth_frame = max(1, -(-n_frames // _TARGET_ANIMATION_FRAMES))
        elif every_nth_frame <= 0:
            raise ValueError("every_nth_frame must be a positive integer")

        fig = animate(
            traj,
            area,
            every_nth_frame=every_nth_frame,
            width=width,
            height=height,
            radius=radius,
            title_note=title_note,
        )

        if save_path is not None:
            save_path = pathlib.Path(save_path)
            if save_path.suffix.lower() == ".html":
                fig.write_html(str(save_path))
            else:
                fig.write_image(str(save_path))
        return fig

    def cleanup(self) -> int:
        """Delete the trajectory file.

        Returns the number of files removed (0 or 1) so callers and
        ``SweepResult.cleanup`` can report totals without re-checking.
        """
        if self.trajectory_file and os.path.exists(self.trajectory_file):
            os.unlink(self.trajectory_file)
            self.trajectory_file = None
            return 1
        return 0


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_SCENARIO_FILE = "scenario.json"


def load_scenario(path: str | os.PathLike) -> Scenario:
    """Load and validate a scenario in format v3.

    ``path`` is a ``scenario.json`` file, a directory holding one, or a ZIP
    archive holding one (its other members are ignored). A file in the old
    format raises :class:`ScenarioFormatError`; the web app converts it.
    """
    resolved = pathlib.Path(path).resolve()
    if resolved.is_dir():
        text = _read_scenario_from_dir(resolved)
    elif resolved.suffix.lower() == ".zip":
        text = _read_scenario_from_zip(resolved)
    else:
        text = resolved.read_text(encoding="utf-8")
    data = json.loads(text)
    validate(data)
    return Scenario(raw=data, source_path=str(resolved))


def _only_json(names: list[str], where: pathlib.Path) -> str:
    """``scenario.json`` if present, else the single ``*.json`` (an old export)."""
    named = [n for n in names if pathlib.PurePosixPath(n).name == _SCENARIO_FILE]
    candidates = named or [n for n in names if n.endswith(".json")]
    if len(candidates) != 1:
        raise ValueError(
            f"{where}: expected one {_SCENARIO_FILE}, found {len(candidates)} "
            f"JSON files: {candidates}"
        )
    return candidates[0]


def _read_scenario_from_dir(resolved: pathlib.Path) -> str:
    names = sorted(p.name for p in resolved.iterdir() if p.is_file())
    return (resolved / _only_json(names, resolved)).read_text(encoding="utf-8")


def _read_scenario_from_zip(resolved: pathlib.Path) -> str:
    import zipfile

    try:
        archive = zipfile.ZipFile(resolved)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"{resolved}: not a valid ZIP archive ({exc}).") from exc
    with archive:
        return archive.read(_only_json(archive.namelist(), resolved)).decode("utf-8")


def save_scenario(scenario: Scenario, path: str | os.PathLike) -> None:
    """Validate ``scenario`` and write it as ``scenario.json``.

    A ``path`` ending in ``.json`` is the file written; one ending in
    ``.zip`` is a ZIP archive holding ``scenario.json``; any other path is
    a directory that receives ``scenario.json``. Parent directories are
    created; the document's key order, ``editor`` included, is kept.
    """
    validate(scenario.raw)
    text = scenario.to_json() + "\n"
    target = pathlib.Path(path)
    suffix = target.suffix.lower()
    if suffix not in (".json", ".zip"):
        target = target / _SCENARIO_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    if suffix != ".zip":
        target.write_text(text, encoding="utf-8")
        return
    import zipfile

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(_SCENARIO_FILE, text)


# ---------------------------------------------------------------------------
# Per-tick loop helpers
# ---------------------------------------------------------------------------
# Each helper owns one slice of what the main loop in ``run_scenario``
# does on every tick. They mutate the dicts/lists passed in (agent
# counters, wait-state, throughput trackers) in place and return
# nothing — keep that contract when adding new ones, otherwise the
# behavioral parity with the upstream loop is easy to break.


def _select_journey_variant(distribution_journeys, rng):
    """Weighted pick over a distribution's journey variants."""
    total_weight = sum(
        v["variant_data"]["percentage"] for v in distribution_journeys
    )
    rand_val = rng.random() * total_weight
    cumulative = 0.0
    for variant_info in distribution_journeys:
        cumulative += variant_info["variant_data"]["percentage"]
        if rand_val <= cumulative:
            return variant_info
    return distribution_journeys[0]


def _require_entry_stage(selected_variant, spawning_info) -> None:
    """Reject a variant none of whose entry stages exists in the scenario."""
    stage_map = spawning_info["stage_map"]
    if any(stage_map.get(stage, -1) != -1 for stage in selected_variant.get("entry_stages", [])):
        return
    raise ValueError(
        "No valid entry stage for variant "
        f"{selected_variant.get('variant_name', selected_variant.get('id'))}"
    )


def _exit_wait_info(
    *, exit_id, exit_info, direct_steering_info, agent_id, seed
) -> dict[str, Any]:
    """Build the path-state record for an agent steered straight to an exit."""
    base_seed = seed + agent_id * 9973
    target = _random_point_in_polygon(
        exit_info["polygon"], random.Random(base_seed)
    )
    stage_configs = {
        sk: {
            "polygon": info.get("polygon"),
            "stage_type": info.get("stage_type", "exit"),
            "waiting_time": float(info.get("waiting_time", 0.0)),
            "waiting_time_distribution": info.get(
                "waiting_time_distribution", "constant"
            ),
            "waiting_time_std": float(info.get("waiting_time_std", 1.0)),
            "enable_throughput_throttling": bool(
                info.get("enable_throughput_throttling", False)
            ),
            "max_throughput": float(info.get("max_throughput", 1.0)),
            "speed_factor": float(info.get("speed_factor", 1.0)),
        }
        for sk, info in direct_steering_info.items()
    }
    return {
        "mode": "path",
        "path_choices": {},
        "stage_configs": stage_configs,
        "current_origin": exit_id,
        "current_target_stage": exit_id,
        "target": target,
        "target_assigned": False,
        "state": "to_target",
        "wait_until": None,
        "inside_since": None,
        "reach_penetration": 0.25,
        "reach_dwell_seconds": 0.2,
        "step_index": 0,
        "base_seed": base_seed,
    }


def _spawn_flow_agents(
    *,
    simulation,
    current_time: float,
    seed: int,
    spawning_info: dict,
    direct_steering_info: dict,
    agent_wait_info: dict | None,
    agent_radii: dict,
    flow_variant_rng,
    flow_param_rngs: dict,
    pending_flow_samples: dict,
) -> None:
    """Create, per source, the next arrival whose due time has come.

    At most one agent per source and step: a blocked arrival waits for the
    first step with room, and the arrivals behind it keep their due times.
    """
    flow_distributions = spawning_info["flow_distributions"]
    agent_counter_per_source = spawning_info["agent_counter_per_source"]

    for source_id, flow_dist in enumerate(flow_distributions):
        arrival = _due_arrival(flow_dist, agent_counter_per_source[source_id], current_time)
        if arrival is None:
            continue

        # Sample radius / v0 ONCE per logical agent and cache it
        # across ticks: an agent that fails all candidate positions
        # reuses the same draw on the next attempt rather than being
        # redrawn (which biases the realized distribution against
        # values that are harder to place).
        base_flow_params = flow_dist["params"]
        if source_id not in pending_flow_samples:
            pending_flow_samples[source_id] = sample_flow_arrival(
                base_flow_params, flow_param_rngs[source_id]
            )
        pending_radius, pending_v0 = pending_flow_samples[source_id]
        flow_params = {
            **base_flow_params,
            "radius": pending_radius,
            "v0": pending_v0,
        }
        premovement = _arrival_premovement(flow_dist, arrival, current_time, pending_v0)
        if premovement is not None:
            flow_params["v0"] = 0.0

        spawned = _try_spawn_one_flow_agent(
            simulation=simulation,
            seed=seed,
            source_id=source_id,
            flow_dist=flow_dist,
            flow_params=flow_params,
            spawning_info=spawning_info,
            direct_steering_info=direct_steering_info,
            agent_wait_info=agent_wait_info,
            agent_radii=agent_radii,
            flow_variant_rng=flow_variant_rng,
            premovement=premovement,
        )
        if spawned:
            agent_counter_per_source[source_id] += 1
            pending_flow_samples.pop(source_id, None)
        _fail_if_strict_overdue(
            flow_dist, agent_counter_per_source[source_id], source_id, current_time, spawning_info
        )


def _due_arrival(flow_dist: dict, spawned: int, current_time: float) -> int | None:
    """Index of the source's next arrival if its due time has come, else None."""
    due_times = flow_dist["arrival_times"]
    if spawned >= len(due_times) or current_time < due_times[spawned]:
        return None
    return spawned


def _arrival_premovement(
    flow_dist: dict, arrival: int, current_time: float, desired_speed: float
) -> dict | None:
    """Pre-movement entry for an arrival created now, or None without one.

    The arrival's clock starts at its creation, so its release time is the
    creation time plus its sampled pre-movement time.
    """
    times = flow_dist.get("arrival_premovement")
    if not times:
        return None
    return {
        "premovement_time": current_time + float(times[arrival]),
        "desired_speed": desired_speed,
        "activated": False,
    }


def _fail_if_strict_overdue(
    flow_dist: dict,
    spawned: int,
    source_id: int,
    current_time: float,
    spawning_info: dict,
) -> None:
    """Stop the run when a strict arrival due by now is still not created.

    Called after this step's attempt: any arrival still waiting with its due
    time reached misses the first step at or after it, be it for lack of
    room or behind a backlog of earlier arrivals.
    """
    due_times = flow_dist["arrival_times"]
    strict = flow_dist["arrival_strict"]
    waiting = range(spawned, len(due_times))
    overdue = itertools.takewhile(lambda i: due_times[i] <= current_time, waiting)
    if not any(strict[i] for i in overdue):
        return
    positions = spawning_info["starting_pos_per_source"][source_id]
    raise RuntimeError(
        f"Failed to spawn agent for flow source {source_id} at time {current_time:.2f}s: "
        f"a strict arrival is not created at its due time. "
        f"Its {len(positions)} spawn positions are blocked or held by earlier arrivals. "
        f"This indicates the spawn area is too crowded or blocked by other agents. "
        f"Consider: 1) Increasing spawn area size, 2) Reducing spawn rate, "
        f"3) Adding more spawn positions, or 4) Checking for obstacles in spawn area."
    )


def _next_agent_ordinal(spawning_info: dict) -> int:
    """Count one more ``add_agent`` call of this run and return the count.

    Arrivals seed their randomness from this ordinal instead of JuPedSim's
    agent id, which counts per process. The count starts at the number of
    initial agents and includes calls JuPedSim rejects, as its id counter
    does, so in a fresh process the ordinal equals the agent id.
    """
    spawning_info["agent_ordinal"] += 1
    return spawning_info["agent_ordinal"]


def _try_spawn_one_flow_agent(
    *,
    simulation,
    seed,
    source_id,
    flow_dist,
    flow_params,
    spawning_info,
    direct_steering_info,
    agent_wait_info,
    agent_radii,
    flow_variant_rng,
    premovement=None,
) -> bool:
    """Try every starting position for this source until one accepts.

    Returns True on a successful spawn, False if every position failed
    (in which case the outer loop stops trying this source for this
    tick — matches the original control flow).
    """
    starting_positions = spawning_info["starting_pos_per_source"][source_id]
    agent_counter_per_source = spawning_info["agent_counter_per_source"]
    selected_variant = None
    selected_variant_info = None

    for j in range(len(starting_positions)):
        pos_index = (agent_counter_per_source[source_id] + j) % len(starting_positions)
        position = starting_positions[pos_index]

        try:
            agent_state = create_agent_state(
                model_type=spawning_info["model_type"],
                params=flow_params,
                global_params=spawning_info["global_parameters"],
            )
            exit_stage_id = None

            if flow_dist.get("journey_info"):
                selected_variant_info = _select_journey_variant(
                    flow_dist["journey_info"], flow_variant_rng
                )
                selected_variant = selected_variant_info["variant_data"]
                _require_entry_stage(selected_variant, spawning_info)
            else:
                exit_stage_id = _find_nearest_exit(
                    position,
                    stage_map=spawning_info.get("stage_map"),
                    exits=spawning_info.get("exits"),
                    exit_geometries=spawning_info.get("exit_geometries"),
                )

            ordinal = _next_agent_ordinal(spawning_info)
            agent_id = add_steered_agent(simulation, position, agent_state)
            agent_radii[agent_id] = flow_params.get("radius", 0.2)
            if premovement is not None:
                spawning_info["premovement_times"][agent_id] = {**premovement, "position": position}

            if (
                selected_variant
                and agent_wait_info is not None
                and direct_steering_info
            ):
                path_state = build_agent_path_state(
                    variant_data=selected_variant,
                    journey_key=(
                        selected_variant_info.get("original_journey_id")
                        if selected_variant_info
                        else None
                    ),
                    transitions=spawning_info.get("transitions", []),
                    direct_steering_info=direct_steering_info,
                    waypoint_routing=spawning_info.get("waypoint_routing", {}),
                    seed=seed,
                    agent_id=ordinal,
                    agent_radius=float(flow_params.get("radius", 0.2)),
                )
                if path_state:
                    agent_wait_info[agent_id] = path_state
            elif (
                not selected_variant
                and agent_wait_info is not None
                and direct_steering_info
            ):
                stage_id_to_exit = {
                    v: k for k, v in spawning_info.get("stage_map", {}).items()
                }
                # The nearest exit comes back as its key or as its stage id.
                exit_id = stage_id_to_exit.get(exit_stage_id, exit_stage_id)
                if exit_id and exit_id in direct_steering_info:
                    agent_wait_info[agent_id] = _exit_wait_info(
                        exit_id=exit_id,
                        exit_info=direct_steering_info[exit_id],
                        direct_steering_info=direct_steering_info,
                        agent_id=ordinal,
                        seed=seed,
                    )

            return True
        except jps.SimulationError as exc:
            if not _is_no_room(exc):
                raise
            continue

    return False


def _is_no_room(error: Exception) -> bool:
    """JuPedSim rejected a placement because an agent or a wall is too close."""
    return "too close to" in str(error)


def _apply_premovement(
    *,
    simulation,
    current_time: float,
    premovement_times: dict,
    agent_speed_state: dict,
) -> None:
    """Release agents whose premovement timer has elapsed."""
    for agent in simulation.agents():
        agent_id = agent.id
        entry = premovement_times.get(agent_id)
        if entry is None or entry["activated"]:
            continue
        if current_time < entry["premovement_time"]:
            continue
        desired_speed = entry["desired_speed"]
        set_agent_desired_speed(agent, desired_speed)
        speed_state = ensure_agent_speed_state(
            agent_speed_state, agent_id, agent
        )
        speed_state["original_speed"] = float(desired_speed)
        speed_state["active_checkpoint"] = None
        entry["activated"] = True


def _advance_direct_steering(
    *,
    simulation,
    agent_speed_state: dict,
    direct_steering_info: dict,
) -> None:
    """Apply per-tick checkpoint-speed updates and prune dead agents."""
    live_agent_ids: set[int] = set()
    for agent in simulation.agents():
        agent_id = int(agent.id)
        live_agent_ids.add(agent_id)
        x, y = extract_agent_xy(agent)
        if x is None or y is None:
            continue
        update_checkpoint_speed(
            agent_speed_state, direct_steering_info,
            agent_id, agent, None, None, x, y,
        )
    for tracked_agent_id in list(agent_speed_state.keys()):
        if tracked_agent_id not in live_agent_ids:
            agent_speed_state.pop(tracked_agent_id, None)


def _advance_path_following(
    *,
    simulation,
    current_time: float,
    agent_wait_info: dict,
    agent_speed_state: dict,
    direct_steering_info: dict,
    checkpoint_throughput_tracker: dict,
) -> None:
    """Drive each path-mode agent through its to_target / waiting / done states."""
    agents_by_id = {agent.id: agent for agent in simulation.agents()}
    for agent_id, wait_info in list(agent_wait_info.items()):
        if wait_info.get("mode") != "path":
            continue
        agent = agents_by_id.get(agent_id)
        if agent is None:
            continue
        x, y = extract_agent_xy(agent)
        if x is None or y is None:
            continue
        wait_info["current_position"] = (x, y)
        _step_path_agent(
            simulation=simulation,
            current_time=current_time,
            agent=agent,
            agent_id=agent_id,
            wait_info=wait_info,
            x=x,
            y=y,
            agent_speed_state=agent_speed_state,
            direct_steering_info=direct_steering_info,
            checkpoint_throughput_tracker=checkpoint_throughput_tracker,
        )


def _step_path_agent(
    *,
    simulation,
    current_time,
    agent,
    agent_id,
    wait_info,
    x,
    y,
    agent_speed_state,
    direct_steering_info,
    checkpoint_throughput_tracker,
) -> None:
    state = wait_info.get("state", "to_target")
    current_target_stage = wait_info.get("current_target_stage")
    stage_cfg = wait_info.get("stage_configs", {}).get(current_target_stage, {})
    target = wait_info.get("target")

    if state == "done":
        update_checkpoint_speed(
            agent_speed_state, direct_steering_info,
            agent_id, agent, None, None, x, y,
        )
        return

    if state == "to_target":
        update_checkpoint_speed(
            agent_speed_state, direct_steering_info,
            agent_id, agent, current_target_stage, stage_cfg, x, y,
        )
        if not wait_info.get("target_assigned", False):
            assign_agent_target(agent, target)
            wait_info["target_assigned"] = True

        reached_target = check_stage_reached(
            wait_info, stage_cfg, x, y, current_time, target,
        )
        if not reached_target:
            return

        # Throttled checkpoints can defer the transition; if the gate
        # rejects us, leave state machine unchanged and try again next tick.
        if not _accept_throughput(
            checkpoint_throughput_tracker, current_target_stage, stage_cfg, current_time
        ):
            return

        if stage_cfg.get("stage_type") == "exit":
            simulation.mark_agent_for_removal(agent)
            wait_info["state"] = "done"
            return

        wait_time = sample_wait_time(
            stage_cfg,
            wait_info.get("base_seed", 0),
            wait_info.get("step_index", 0),
        )
        if wait_time > 0:
            wait_info["state"] = "waiting"
            wait_info["wait_until"] = current_time + wait_time
        else:
            advance_path_target(wait_info)
        return

    if state == "waiting":
        update_checkpoint_speed(
            agent_speed_state, direct_steering_info,
            agent_id, agent, current_target_stage, stage_cfg, x, y,
        )
        if current_time >= float(wait_info.get("wait_until", current_time)):
            advance_path_target(wait_info)


def _accept_throughput(
    tracker: dict, wp_key, stage_cfg: dict, current_time: float
) -> bool:
    """Throughput gate for a checkpoint transition. Records the exit time on accept."""
    if not stage_cfg.get("enable_throughput_throttling", False):
        return True
    max_throughput = float(stage_cfg.get("max_throughput", 1.0))
    if not wp_key or max_throughput <= 0:
        return True
    min_interval = 1.0 / max_throughput
    last = tracker.get(wp_key, {"last_exit_time": -9999}).get("last_exit_time", -9999)
    if current_time - last < min_interval:
        return False
    tracker[wp_key] = {"last_exit_time": current_time}
    return True


def _flush_trajectory_rows(writer) -> None:
    """Write the rows the HDF5 writer still buffers, so a mid-run read is complete.

    JuPedSim's writer offers no public flush and writes its last rows only
    on close.
    """
    if writer._record_idx == 0:
        return
    writer._append(writer._trajectory_ds, writer._trajectory_buffer, writer._record_idx)
    writer._record_idx = 0


class ScenarioRunner:
    """Drive a scenario tick-by-tick with inspection between steps.

    Matches the imperative shape of ``jupedsim.Simulation`` so users
    familiar with the lower-level API feel at home::

        with ScenarioRunner(scenario, seed=42) as runner:
            runner.run_until(10.0)
            print(runner.elapsed_time, runner.agent_count)
            # mutate the simulation or scenario here, then continue:
            runner.run_until(20.0)
            result = runner.result()

    To run all the way to ``scenario.max_simulation_time``, call
    ``run_until()`` with no argument (the loop also stops early once
    every agent has evacuated)::

        with ScenarioRunner(scenario, seed=42) as runner:
            runner.run_until()
            result = runner.result()

    Outside a context manager you can call ``close()`` directly; the
    trajectory file survives ``close()`` so the returned
    ``ScenarioResult`` keeps working.

    ``engine="native"`` runs the scenario on native JuPedSim targets and
    routes, see :mod:`jupedsim_scenarios.engine`.
    """

    _engine: Engine | None = None

    def __init__(
        self,
        scenario: Scenario,
        *,
        seed: int | None = None,
        dt: float | None = None,
        every_nth_frame: int = 10,
        output_path: str | pathlib.Path | None = None,
        engine: Literal["old", "native"] = "old",
    ):
        if _ensure_choice("engine", engine, {"old", "native"}) == "native":
            self._start_native(
                scenario.raw,
                seed=seed,
                dt=dt,
                every_nth_frame=every_nth_frame,
                output_path=output_path,
            )
            return
        engine_dict, walkable_wkt = to_engine_input(scenario.raw)
        self._names_from: dict | None = scenario.raw
        self._start(
            engine_dict,
            walkable_wkt,
            seed=seed,
            dt=dt,
            every_nth_frame=every_nth_frame,
            output_path=output_path,
        )

    @classmethod
    def _from_engine_input(cls, engine: dict, walkable_wkt: str, **kwargs) -> ScenarioRunner:
        """Run an engine dictionary directly; for tests of engine paths v3 cannot reach."""
        runner = cls.__new__(cls)
        runner._names_from = None
        runner._start(engine, walkable_wkt, **kwargs)
        return runner

    def _start(
        self,
        engine: dict,
        walkable_wkt: str,
        *,
        seed: int | None = None,
        dt: float | None = None,
        every_nth_frame: int = 10,
        output_path: str | pathlib.Path | None = None,
    ) -> None:
        _ensure_positive_int("every_nth_frame", every_nth_frame)
        settings = engine["config"]["simulation_settings"]
        sim_params = dict(settings["simulationParams"])
        # The engine names the model by its earlier library name.
        model_type = sim_params["model_type"]
        if dt is None:
            dt = sim_params.get("dt")
        if dt is not None:
            _ensure_positive_number("dt", dt)
        self._max_time = sim_params.get("max_simulation_time", 300)
        self._walkable_polygon = wkt.loads(walkable_wkt)
        self._seed = _ensure_seed(seed) if seed is not None else settings.get("baseSeed", 42)
        self._every_nth_frame = every_nth_frame
        self._closed = False

        model = _build_model(model_type, sim_params)

        self._choose_output_file(output_path)

        # Everything below this point can fail; on failure we tear down
        # the writer, the config tempfile, and the runner-owned
        # trajectory tempfile so __init__ never leaks resources.
        try:
            with _errors_name_v3_ids(self._names_from):
                agent_radii, spawning_info = self._initialize(
                    engine, model, model_type, sim_params, dt, every_nth_frame
                )
        except Exception:
            self._close_partial_init()
            raise
        self._after_initialize(agent_radii, spawning_info)

    def _choose_output_file(self, output_path: str | pathlib.Path | None) -> None:
        if output_path is None:
            trajectory_tmp = tempfile.NamedTemporaryFile(suffix=".h5", delete=False)
            self._output_file: str = trajectory_tmp.name
            trajectory_tmp.close()
            self._owns_output = True
        else:
            self._output_file = str(pathlib.Path(output_path).resolve())
            pathlib.Path(self._output_file).parent.mkdir(parents=True, exist_ok=True)
            self._owns_output = False

    def _start_native(
        self,
        data: dict,
        *,
        seed: int | None,
        dt: float | None,
        every_nth_frame: int,
        output_path: str | pathlib.Path | None,
    ) -> None:
        from .engine import Engine

        _ensure_positive_int("every_nth_frame", every_nth_frame)
        if dt is not None:
            _ensure_positive_number("dt", dt)
        if seed is not None:
            seed = _ensure_seed(seed)
        self._names_from = None
        self._max_time = data["simulation"]["max_time"]
        self._every_nth_frame = every_nth_frame
        self._closed = False
        self._choose_output_file(output_path)
        try:
            self._writer = jps.Hdf5TrajectoryWriter(
                output_file=pathlib.Path(self._output_file),
                every_nth_frame=every_nth_frame,
            )
            self._engine = Engine(data, seed=seed, dt=dt, writer=self._writer)
        except Exception:
            self._close_partial_init()
            raise
        self._simulation = self._engine.simulation
        self._seed = self._engine.seed
        self._walkable_polygon = self._engine.walkable_polygon

    def _initialize(self, engine, model, model_type, sim_params, dt, every_nth_frame):
        """Create writer, simulation and agents; return agent radii and spawning info."""
        self._writer = jps.Hdf5TrajectoryWriter(
            output_file=pathlib.Path(self._output_file),
            every_nth_frame=every_nth_frame,
        )
        sim_kwargs: dict[str, Any] = dict(
            model=model,
            geometry=build_geometry(self._walkable_polygon),
            trajectory_writer=self._writer,
        )
        if dt is not None:
            sim_kwargs["dt"] = dt
        self._simulation = jps.Simulation(**sim_kwargs)

        config_tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
        self._config_tmp_path: str = config_tmp.name
        json.dump(engine, config_tmp, indent=2)
        config_tmp.close()

        walkable_area = SimpleNamespace(polygon=self._walkable_polygon)
        global_parameters = SimpleNamespace(**sim_params)
        _, _, agent_radii, spawning_info = initialize_simulation_from_json(
            self._config_tmp_path,
            self._simulation,
            walkable_area,
            seed=self._seed,
            model_type=model_type,
            global_parameters=global_parameters,
        )
        return agent_radii, spawning_info

    def _after_initialize(self, agent_radii, spawning_info) -> None:
        self._agent_radii = agent_radii
        self._spawning_info = spawning_info
        self._initial_agent_count = int(self._simulation.agent_count())
        spawning_info["agent_ordinal"] = self._initial_agent_count

        # Per-tick mutable state, hoisted from the previous monolithic
        # run_scenario into instance attributes so step() can mutate
        # them across calls.
        self._has_flow_spawning: bool = spawning_info.get("has_flow_spawning", False)
        self._num_agents_per_source: list[int] = spawning_info.get(
            "num_agents_per_source", []
        )
        self._agent_counter_per_source: list[int] = spawning_info.get(
            "agent_counter_per_source", []
        )
        self._flow_distributions: list[dict] = spawning_info.get("flow_distributions", [])
        self._has_premovement: bool = spawning_info.get("has_premovement", False)
        self._premovement_times: dict = spawning_info.get("premovement_times", {})
        self._direct_steering_info: dict = spawning_info.get("direct_steering_info", {})
        self._agent_wait_info: dict = spawning_info.get("agent_wait_info", {})
        self._checkpoint_throughput_tracker: dict[Any, dict[str, float]] = {}
        self._agent_speed_state: dict[int, dict[str, Any]] = {}
        self._flow_variant_rng = random.Random(self._seed)
        # Per-source RNGs for flow-spawn agent parameter sampling. Seed
        # from a stable distribution identity (dist_key/dist_index) and
        # use np.random.RandomState to match services/simulation_service.py
        # — given the same seed, both runners must produce the same
        # sampled sequence.
        self._flow_param_rngs = {
            i: np.random.RandomState(self._seed + _stable_flow_rng_offset(d, i))
            for i, d in enumerate(self._flow_distributions)
        }
        # Cache one (radius, v0) per source while a spawn is pending so
        # that an agent that fails all candidate positions reuses the
        # same draw on the next attempt instead of being redrawn (which
        # biases the realized distribution).
        self._pending_flow_samples: dict[int, tuple[float, float]] = {}

    # -- introspection ------------------------------------------------

    @property
    def elapsed_time(self) -> float:
        return float(self._simulation.elapsed_time())

    @property
    def agent_count(self) -> int:
        return int(self._simulation.agent_count())

    @property
    def seed(self) -> int:
        return self._seed

    def agents(self):
        """Iterate over live agents (delegates to ``jupedsim.Simulation.agents``)."""
        return self._simulation.agents()

    @property
    def simulation(self):
        """The underlying ``jupedsim.Simulation``. Use this when the higher-level
        API doesn't cover what you need; mutate at your own risk."""
        return self._simulation

    def _should_continue(self) -> bool:
        if self._engine is not None:
            return not self._engine.finished
        if self.agent_count > 0:
            return True
        if not self._has_flow_spawning:
            return False
        return sum(self._agent_counter_per_source) < sum(self._num_agents_per_source)

    def _check_open(self) -> None:
        """Reject step/run_until/result after close()."""
        if self._closed:
            raise RuntimeError(
                "ScenarioRunner is closed: the trajectory writer has been "
                "released and the config tempfile removed. Create a new "
                "ScenarioRunner to run again."
            )

    # -- stepping -----------------------------------------------------

    def step(self) -> None:
        """Advance one iteration tick (all per-tick helpers + simulation.iterate)."""
        self._check_open()
        if self._engine is not None:
            self._engine.step()
            return
        with _errors_name_v3_ids(self._names_from):
            self._step()

    def _step(self) -> None:
        current_time = self._simulation.elapsed_time()
        if self._has_flow_spawning:
            _spawn_flow_agents(
                simulation=self._simulation,
                current_time=current_time,
                seed=self._seed,
                spawning_info=self._spawning_info,
                direct_steering_info=self._direct_steering_info,
                agent_wait_info=self._agent_wait_info,
                agent_radii=self._agent_radii,
                flow_variant_rng=self._flow_variant_rng,
                flow_param_rngs=self._flow_param_rngs,
                pending_flow_samples=self._pending_flow_samples,
            )
        if self._has_premovement:
            _apply_premovement(
                simulation=self._simulation,
                current_time=current_time,
                premovement_times=self._premovement_times,
                agent_speed_state=self._agent_speed_state,
            )
        if self._direct_steering_info:
            _advance_direct_steering(
                simulation=self._simulation,
                agent_speed_state=self._agent_speed_state,
                direct_steering_info=self._direct_steering_info,
            )
        if self._direct_steering_info and self._agent_wait_info:
            _advance_path_following(
                simulation=self._simulation,
                current_time=current_time,
                agent_wait_info=self._agent_wait_info,
                agent_speed_state=self._agent_speed_state,
                direct_steering_info=self._direct_steering_info,
                checkpoint_throughput_tracker=self._checkpoint_throughput_tracker,
            )
        self._simulation.iterate()

    def run_until(self, target_time: float | None = None) -> None:
        """Run forward until ``elapsed_time >= target_time``.

        ``target_time=None`` (default) means the scenario's ``max_simulation_time``
        when the runner was created
        — i.e. "run to completion". Stops early once every agent has
        evacuated (and any flow spawning has emptied its budget).

        ``target_time`` is clamped to that time
        so callers can't drive the simulation past the scenario's
        configured horizon by accident. ``target_time=0`` is accepted
        and is a no-op at ``t=0``.
        """
        self._check_open()
        if target_time is None:
            target_time = self._max_time
        _ensure_non_negative_number("target_time", target_time)
        target_time = min(target_time, self._max_time)
        while self.elapsed_time < target_time and self._should_continue():
            self.step()

    # -- result + teardown -------------------------------------------

    def result(self) -> ScenarioResult:
        """Build a ``ScenarioResult`` reflecting the runner's current state.

        Safe to call multiple times — each invocation snapshots the
        live metrics. The runner does NOT close the writer when
        ``result()`` is called, so subsequent ``step()`` / ``run_until``
        calls keep appending to the same trajectory file.
        """
        self._check_open()
        _flush_trajectory_rows(self._writer)
        evacuation_time = float(self._simulation.elapsed_time())
        remaining = int(self._simulation.agent_count())
        total_agents, evacuated, not_created = self._agent_counts(remaining)
        max_time = self._max_time

        all_evacuated = remaining == 0 and not_created == 0
        timed_out = evacuation_time >= max_time and not all_evacuated
        # Agents on closed routes go round until max_time; that is the end of the run.
        settled = timed_out and self._engine is not None and self._engine.settled
        if all_evacuated:
            status = "completed"
            message = "All agents evacuated before reaching the maximum simulation time."
        elif settled:
            status = "completed"
            message = (
                "Simulation reached max_simulation_time; "
                "every remaining agent is on a closed route."
            )
        elif timed_out:
            status = "timeout"
            message = "Simulation reached max_simulation_time with remaining agents."
            if not_created:
                message += f" {not_created} declared arrival(s) were not created."
        else:
            status = "incomplete"
            message = (
                "Simulation stopped before all agents evacuated and before "
                "max_simulation_time."
            )

        dt = float(self._simulation.delta_time())
        frame_rate = 1.0 / (dt * self._every_nth_frame) if dt > 0 else 0.0
        metrics = {
            "success": all_evacuated or settled,
            "status": status,
            "message": message,
            "evacuation_time": round(evacuation_time, 2),
            "total_agents": total_agents,
            "agents_evacuated": evacuated,
            "agents_remaining": remaining,
            "arrivals_not_created": not_created,
            "all_evacuated": all_evacuated,
            "frame_rate": frame_rate,
            "dt": dt,
            "seed": self._seed,
            "walkable_polygon": self._walkable_polygon,
        }
        if self._engine is None:
            return ScenarioResult(metrics=metrics, trajectory_file=self._output_file)
        return ScenarioResult(
            metrics=metrics,
            trajectory_file=self._output_file,
            agent_ids=dict(self._engine.agent_ids),
            region_names=self._engine.region_names,
        )

    def _agent_counts(self, remaining: int) -> tuple[int, int, int]:
        """Agents created so far, agents evacuated and declared arrivals not created."""
        if self._engine is not None:
            counts = self._engine.counts()
            return counts["created"], counts["evacuated"], counts["arrivals_not_created"]
        total_agents = self._initial_agent_count
        if not self._has_flow_spawning:
            return total_agents, total_agents - remaining, 0
        created = total_agents + sum(self._agent_counter_per_source)
        not_created = sum(self._num_agents_per_source) - sum(self._agent_counter_per_source)
        return created, created - remaining, not_created

    def _close_partial_init(self) -> None:
        """Best-effort cleanup for __init__ failure paths.

        Closes whatever was constructed so far and removes the
        runner-owned trajectory tempfile so a failed __init__ doesn't
        leak. Safe to call multiple times.
        """
        writer = getattr(self, "_writer", None)
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass
        config_path = getattr(self, "_config_tmp_path", None)
        if config_path is not None:
            try:
                os.unlink(config_path)
            except OSError:
                pass
        if self._owns_output:
            try:
                os.unlink(self._output_file)
            except OSError:
                pass
        self._closed = True

    def close(self) -> None:
        """Close the trajectory writer and clean up the config tempfile.

        Idempotent. Does NOT remove the trajectory file — call
        ``ScenarioResult.cleanup()`` for that, or just keep the file.
        """
        if self._closed:
            return
        try:
            self._writer.close()
        except Exception:
            pass
        if self._engine is None:
            # The native engine writes no config tempfile.
            try:
                os.unlink(self._config_tmp_path)
            except Exception:
                pass
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        del exc_type, tb
        try:
            self.close()
        finally:
            # On exception inside the with block, remove the runner-owned
            # trajectory tempfile so failed runs don't leak. Matches the
            # previous run_scenario behaviour.
            if exc is not None and self._owns_output:
                try:
                    os.unlink(self._output_file)
                except OSError:
                    pass
        return False


def run_scenario(
    scenario: Scenario,
    *,
    seed: int | None = None,
    dt: float | None = None,
    every_nth_frame: int = 10,
    output_path: str | pathlib.Path | None = None,
    engine: Literal["old", "native"] = "old",
) -> ScenarioResult:
    """Run a scenario to completion. Thin wrapper around ``ScenarioRunner``."""
    with ScenarioRunner(
        scenario,
        seed=seed,
        dt=dt,
        every_nth_frame=every_nth_frame,
        output_path=output_path,
        engine=engine,
    ) as runner:
        runner.run_until()
        return runner.result()
