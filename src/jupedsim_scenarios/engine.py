"""An engine that runs a scenario format v3 document on native JuPedSim targets.

Every exit and waypoint becomes a JuPedSim target with one route, "from
wherever you are, go to this target". An agent carries the targets of its
v3 route and an index; when JuPedSim reports that it reached its current
target, the engine reroutes it to the next one. An exit removes the agent.

A waypoint with a waiting time or a throughput limit holds the agent
before it goes on (see :mod:`jupedsim_scenarios.behaviours`). An exit with
a throughput limit gets a gate, an unnamed waypoint over its areas: the
route to the exit leads to the gate, and an agent the gate lets through
is removed at once, recorded as leaving through the exit. Walking on into
the exit instead would make the spacing of removals depend on how far the
crowd has pushed a queued agent out of the area.

Speed zones and pre-movement set the agents' desired speed (see
:mod:`jupedsim_scenarios.speed`).

Agents get run-local ids 1, 2, 3, ... in creation order; JuPedSim's ids
count per process and are kept only in :attr:`Engine.agent_ids`.
"""

from __future__ import annotations

import random
import zlib
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import jupedsim as jps
import numpy as np
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from .behaviours import Holds
from .engine_input import PROFILE_FIELDS, _complete_profile, _percentages, _translate_model
from .format_v3 import ScenarioFormatError, validate
from .geometry import area_of, build_geometry
from .population import GROUPS_KEY, resolve_groups
from .premovement import sample_premovement
from .runner import _build_model
from .simulation_init import (
    _distribute_positions_by_number,
    _get_max_agent_radius,
    _sample_agent_values_with_profiles,
    create_agent_state,
)
from .speed import Speeds

_NOT_YET = "not supported yet"


def _unsupported(path: str, feature: str) -> NotImplementedError:
    return NotImplementedError(f"{path}: {feature} {_NOT_YET}")


def _reject_start_area_features(data: dict) -> None:
    for name, area in data["start_areas"].items():
        if "arrivals" in area:
            raise _unsupported(f"start_areas.{name}", "arrivals are")


def _reject_profile_fields(data: dict) -> None:
    for name, profile in data.get("agent_profiles", {}).items():
        extra = [field for field in profile if field not in PROFILE_FIELDS]
        if extra:
            raise _unsupported(f"agent_profiles.{name}.{extra[0]}", "a per-profile model field is")


def _reject_open_ends(data: dict) -> None:
    exits = data.get("exits", {})
    if not exits:
        raise _unsupported("exits", "a scenario without an exit is")
    for name, route in data.get("routes", {}).items():
        if route["targets"][-1] not in exits:
            raise _unsupported(f"routes.{name}", "a route that does not end in an exit is")


def _reject_unsupported(data: dict) -> None:
    """Raise for features the engine does not run yet, naming the element."""
    _reject_start_area_features(data)
    _reject_profile_fields(data)
    _reject_open_ends(data)


def _stream_seed(seed: int, area_id: str, purpose: str) -> int:
    """Seed of one random stream of a start area, independent of the others."""
    return (seed + zlib.crc32(f"{area_id}:{purpose}".encode())) % (2**31)


def _sampling_params(data: dict, area_id: str, area: dict) -> dict:
    """Radius and speed parameters of a start area, as the sampling helpers read them."""
    model = data["model"]
    if "profiles" not in area:
        defaults = model.get("agent_defaults", {})
        return {field: defaults[field] for field in PROFILE_FIELDS if field in defaults}
    items = area["profiles"]
    shares = _percentages([item["share"] for item in items])
    for i, share in enumerate(shares):
        if share < 1:
            raise ScenarioFormatError(
                f"start_areas.{area_id}.profiles[{i}].share", "must come to at least 1 %"
            )
    profiles = {
        item["profile"]: _complete_profile(
            item["profile"], data["agent_profiles"][item["profile"]], model
        )
        for item in items
    }
    mix = [{"profile": item["profile"], "share": s} for item, s in zip(items, shares, strict=True)]
    return {GROUPS_KEY: resolve_groups(mix, profiles)}


def _initial_number(data: dict, area_id: str, area: dict) -> int:
    initial = area["initial"]
    if "number" in initial:
        return int(initial["number"])
    number = round(initial["density"] * area_of(data, area["region"], area["boundary"]))
    if number == 0:
        raise ScenarioFormatError(
            f"start_areas.{area_id}.initial.density", "gives no agents for this start area"
        )
    return number


@dataclass
class _Agent:
    """Where one agent is on its route."""

    local_id: int
    targets: list[str]
    radius: float
    index: int = 0

    @property
    def current(self) -> str:
        return self.targets[self.index]


class Engine:
    """Run a validated-on-entry v3 document step by step on native targets."""

    def __init__(self, data: dict, *, seed: int | None, dt: float | None, writer) -> None:
        validate(data)
        _reject_unsupported(data)
        self._data = data
        self.seed: int = seed if seed is not None else int(data["simulation"]["seed"])
        self._max_time = float(data["simulation"]["max_time"])
        self._built = build_geometry(data)
        params = _translate_model(data)
        self._model_type: str = params["model_type"]
        self._model_params = SimpleNamespace(**params)
        try:
            self.simulation = jps.Simulation(
                model=_build_model(self._model_type, params),
                geometry=self._built.geometry,
                trajectory_writer=writer,
                dt=dt if dt is not None else data["simulation"]["dt"],
            )
        except jps.SimulationError as error:
            # The floor fields reject a geometry with walkable cells no path reaches.
            raise ScenarioFormatError("geometry", str(error)) from error
        # For a gated exit _targets holds the exit, _entries and _routes its
        # gate; for any other target the two are the same.
        self._targets: dict[str, jps.RouteTarget] = {}
        self._entries: dict[str, jps.RouteTarget] = {}
        self._routes: dict[str, jps.Route] = {}
        self._holds = Holds(data, self.seed)
        # Agents a gate let through: JuPedSim id to the exit they leave by.
        self._leaving: dict[int, str] = {}
        self._add_targets()
        self._speeds = Speeds(data, self._built, self.simulation)
        self._agents: dict[int, _Agent] = {}
        self.agent_ids: dict[int, int] = {}
        self.exits_taken: dict[int, str | None] = {}
        self._evacuated = 0
        self._declared = 0
        for area_id, area in data["start_areas"].items():
            self._create_initial(area_id, area)
        self._handle_events()

    # -- set-up -------------------------------------------------------------

    def _add_targets(self) -> None:
        """Every exit, and every waypoint a route names."""
        used = {t for route in self._data.get("routes", {}).values() for t in route["targets"]}
        for name, spec in self._data.get("exits", {}).items():
            self._add_target(f"exits.{name}", name, jps.Exit(self._areas(spec)))
            if self._holds.gated(name):
                self._add_gate(f"exits.{name}", name, spec)
        for name, spec in self._data.get("waypoints", {}).items():
            if name in used:
                self._add_target(f"waypoints.{name}", name, jps.Waypoint(self._areas(spec)))

    def _areas(self, spec: dict) -> list:
        regions = self._built.regions
        return [
            ([(x, y) for x, y in area["boundary"]], regions[area["region"]])
            for area in spec["areas"]
        ]

    def _add_target(self, path: str, name: str, description) -> None:
        try:
            target = self.simulation.add_target(description, name=name)
        except jps.SimulationError as error:
            raise ScenarioFormatError(path, str(error)) from error
        self._targets[name] = target
        self._entries[name] = target
        self._routes[name] = self._route_to(target)

    def _add_gate(self, path: str, name: str, spec: dict) -> None:
        try:
            gate = self.simulation.add_target(jps.Waypoint(self._areas(spec)))
        except jps.SimulationError as error:
            raise ScenarioFormatError(path, str(error)) from error
        self._entries[name] = gate
        self._routes[name] = self._route_to(gate)

    def _route_to(self, target: jps.RouteTarget) -> jps.Route:
        return self.simulation.add_route([jps.FixedTransition(jps.AGENT_LOCATION, target)])

    def _positions(self, area_id: str, area: dict, params: dict, number: int) -> list:
        spawn_area = Polygon(area["boundary"]).intersection(self._built.polygon(area["region"]))
        radius = _get_max_agent_radius(params)
        try:
            return _distribute_positions_by_number(
                spawn_area,
                number,
                2 * radius,
                radius,
                _stream_seed(self.seed, area_id, "placement"),
            )
        except (ValueError, jps.SimulationError) as error:
            raise ScenarioFormatError(f"start_areas.{area_id}", str(error)) from error

    def _create_initial(self, area_id: str, area: dict) -> None:
        number = _initial_number(self._data, area_id, area)
        self._declared += number
        params = _sampling_params(self._data, area_id, area)
        positions = self._positions(area_id, area, params, number)
        sample_rng = np.random.RandomState(_stream_seed(self.seed, area_id, "profiles"))
        radii, speeds, _ = _sample_agent_values_with_profiles(params, number, sample_rng)
        moves_at = self._premovement(area_id, area, number)
        route_rng = random.Random(_stream_seed(self.seed, area_id, "routes"))
        region = self._built.regions[area["region"]]
        for (x, y), radius, speed, moves in zip(positions, radii, speeds, moves_at, strict=True):
            location = region.at(float(x), float(y))
            state = create_agent_state(
                self._model_type,
                {"radius": float(radius), "v0": float(speed)},
                self._model_params,
            )
            targets = self._choose_targets(area, location, route_rng)
            agent_id = self._add_agent(
                f"start_areas.{area_id}", location, targets, state, float(radius)
            )
            self._speeds.add(agent_id, float(speed), moves)

    def _premovement(self, area_id: str, area: dict, number: int) -> list[float | None]:
        """When each agent of the area may start to move; ``None`` without pre-movement."""
        spec = area.get("premovement")
        if spec is None:
            return [None] * number
        seed = self.seed if spec.get("seed") is None else int(spec["seed"])
        stream = _stream_seed(seed, area_id, "premovement:initial")
        return list(sample_premovement(spec["distribution"], spec["a"], spec["b"], number, stream))

    def _choose_targets(self, area: dict, location, rng: random.Random) -> list[str]:
        """The agent's route by weight, or the exit with the lowest travel time."""
        if "routes" in area:
            items = area["routes"]
            chosen = rng.choices(items, weights=[item["weight"] for item in items])[0]
            return list(self._data["routes"][chosen["route"]]["targets"])
        exits = list(self._data["exits"])
        travel = self.simulation.travel_time
        return [min(exits, key=lambda name: travel(self._targets[name], location))]

    def _add_agent(self, path: str, location, targets: list[str], state, radius: float) -> int:
        """Add the agent; returns its JuPedSim id."""
        try:
            agent = self.simulation.add_agent(location, route=self._routes[targets[0]], state=state)
        except jps.SimulationError as error:
            raise ScenarioFormatError(path, str(error)) from error
        local_id = len(self.agent_ids) + 1
        self.agent_ids[agent.id] = local_id
        self._agents[agent.id] = _Agent(local_id, targets, radius)
        return agent.id

    # -- stepping -----------------------------------------------------------

    def _handle_events(self) -> None:
        """Count removals, act on arrivals, let held agents go on and set speeds."""
        for removal in self.simulation.removed_agents():
            self._speeds.remove(removal.agent_id)
            agent = self._agents.pop(removal.agent_id)
            gated = self._leaving.pop(removal.agent_id, None)
            self.exits_taken[agent.local_id] = removal.exit.name if removal.exit else gated
            self._evacuated += 1
        for record in self.simulation.reached_targets():
            self._arrive(record)
        for agent_id in self._holds.released(self.time):
            self._release(agent_id)
        self._speeds.update(self.time)

    def _arrive(self, record) -> None:
        agent = self._agents.get(record.agent_id)
        if agent is None or record.target != self._entries[agent.current]:
            return  # a location it was steered to, or its exit behind a gate
        name = agent.current
        if self._holds.gated(name):
            self._holds.queue(record.agent_id, name)
            self._steer(record.agent_id, record.location)
            return
        if self._holds.waits(name):
            self._wait(record, agent)
            return
        self._advance(record.agent_id, agent)

    def _wait(self, record, agent: _Agent) -> None:
        """Start the wait and steer the agent into the area it entered."""
        region = self._built.region_ids[record.location.region_id]
        room = self._room(agent.current, region, record.location, agent.radius)
        point = self._holds.wait(record.agent_id, agent.local_id, agent.current, room, record.time)
        if point is None:
            self._steer(record.agent_id, record.location)  # the area is too narrow for it
            return
        self._steer(record.agent_id, self._built.regions[region].at(*point))

    def _room(self, name: str, region: str, location, radius: float):
        """Where in the target's nearest area in ``region`` the agent can stand."""
        here = Point(location.x, location.y)
        areas = [a for a in self._data["waypoints"][name]["areas"] if a["region"] == region]
        area = min(areas, key=lambda a: Polygon(a["boundary"]).distance(here))
        walkable = Polygon(area["boundary"]).intersection(self._built.polygon(region))
        return walkable.buffer(-radius)

    def _steer(self, agent_id: int, location) -> None:
        self.simulation.agent(agent_id).reroute(steer_to=location)

    def _release(self, agent_id: int) -> None:
        agent = self._agents.get(agent_id)
        if agent is None:
            return
        if agent.current in self._data["exits"]:
            self._leaving[agent_id] = agent.current
            self.simulation.mark_agent_for_removal(self.simulation.agent(agent_id))
            return
        self._advance(agent_id, agent)

    def _advance(self, agent_id: int, agent: _Agent) -> None:
        agent.index += 1
        if agent.index == len(agent.targets):
            return  # reached its exit; JuPedSim removes it
        self.simulation.agent(agent_id).reroute(route=self._routes[agent.current])

    def step(self) -> None:
        """Advance one time step."""
        self.simulation.iterate()
        self._handle_events()

    @property
    def time(self) -> float:
        return float(self.simulation.elapsed_time())

    @property
    def finished(self) -> bool:
        """True once no agent is left or ``max_time`` is reached."""
        return self.simulation.agent_count() == 0 or self.time >= self._max_time

    def counts(self) -> dict[str, int]:
        created = len(self.agent_ids)
        return {
            "declared": self._declared,
            "created": created,
            "evacuated": self._evacuated,
            "remaining": int(self.simulation.agent_count()),
            "arrivals_not_created": 0,
        }

    @property
    def region_names(self) -> dict[int, str]:
        """JuPedSim region id to v3 region or connector id."""
        return dict(self._built.region_ids)

    @property
    def walkable_polygon(self) -> Any:
        """Union of all regions' polygons (connectors by their projection)."""
        return unary_union(list(self._built.polygons.values()))
