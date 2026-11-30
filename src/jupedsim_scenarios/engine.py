"""An engine that runs a scenario format v3 document on native JuPedSim targets.

Every exit and waypoint becomes a JuPedSim target with one route, "from
wherever you are, go to this target". An agent carries the targets of its
v3 route and an index; when JuPedSim reports that it reached its current
target, the engine reroutes it to the next one. An exit removes the agent.
A closed route, one that does not end in an exit, starts again at its
first target, so its agents go round until ``max_time``.

A waypoint with a waiting time or a throughput limit holds the agent
before it goes on (see :mod:`jupedsim_scenarios.behaviours`). JuPedSim
reports a waypoint reached at the edge of its area; the engine steers the
agent to a point inside, and its wait starts once it stands inside the
area as drawn, or at once if no agent can stand there. An exit with
a throughput limit gets a gate, an unnamed waypoint over its areas: the
route to the exit leads to the gate, and an agent the gate lets through
is removed at once, recorded as leaving through the exit. Walking on into
the exit instead would make the spacing of removals depend on how far the
crowd has pushed a queued agent out of the area.

Speed zones and pre-movement set the agents' desired speed (see
:mod:`jupedsim_scenarios.speed`). Start areas draw and place their agents
(see :mod:`jupedsim_scenarios.agents`); arrivals are created when due (see
:mod:`jupedsim_scenarios.arrivals`).

Agents get run-local ids 1, 2, 3, ... in creation order; JuPedSim's ids
count per process and are kept only in :attr:`Engine.agent_ids`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import jupedsim as jps
import shapely
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from .agents import StartArea, checked_model, initial_number, stream_seed
from .arrivals import Arrivals
from .behaviours import Holds
from .format_v3 import ScenarioFormatError
from .geometry import build_geometry, region_heights, target_area_boundaries, too_thin
from .model import _build_model
from .speed import Speeds

# JuPedSim counts an agent as arrived at a target when it stands in a
# floor-field cell whose centre lies in the target's area. An agent stays
# its radius and a gap away from a wall; the largest gap measured at the
# models' defaults is 0.22 m (SocialForceModel). A target area at a wall
# needs this stand-off and half a cell of depth so that a cell an agent
# can stand in lies in it wherever the wall falls on the cell lattice.
_WALL_GAP = 0.25
_DEFAULT_RADIUS = 0.2


def _largest_radius(data: dict) -> float:
    """The largest radius an agent of the document is drawn around."""
    defaults = data["model"].get("agent_defaults", {})
    radii = [float(defaults.get("radius", _DEFAULT_RADIUS))]
    for profile in data.get("agent_profiles", {}).values():
        if "radius" in profile:
            spec = profile["radius"]
            radii.append(float(spec["mean"]) + float(spec.get("std") or 0.0))
    return max(radii)


def _standoff(data: dict) -> float:
    """How far from a wall every agent of the document may stop."""
    return _largest_radius(data) + _WALL_GAP


@dataclass
class _Agent:
    """Where one agent is on its route."""

    local_id: int
    targets: list[str]
    radius: float
    closed: bool
    index: int = 0

    @property
    def current(self) -> str:
        return self.targets[self.index]


class Engine:
    """Run a validated-on-entry v3 document step by step on native targets."""

    def __init__(self, data: dict, *, seed: int | None, dt: float | None, writer) -> None:
        params = checked_model(data)
        self._data = data
        self.seed: int = seed if seed is not None else int(data["simulation"]["seed"])
        self._max_time = float(data["simulation"]["max_time"])
        self._built = build_geometry(data)
        self._model_type: str = params["model_type"]
        self._model_params = SimpleNamespace(**params)
        model = _build_model(self._model_type, params)
        try:
            self.simulation = jps.Simulation(
                model=model,
                geometry=self._built.geometry,
                trajectory_writer=writer,
                dt=dt if dt is not None else data["simulation"]["dt"],
            )
        except jps.SimulationError as error:
            # The floor fields reject a geometry with walkable cells no path
            # reaches; JuPedSim's message says so, or names another cause.
            message = f"JuPedSim could not set up the simulation: {error}"
            raise ScenarioFormatError("geometry", message) from error
        # For a gated exit _targets holds the exit, _entries and _routes its
        # gate; for any other target the two are the same.
        self._targets: dict[str, jps.RouteTarget] = {}
        self._entries: dict[str, jps.RouteTarget] = {}
        self._routes: dict[str, jps.Route] = {}
        self._holds = Holds(data, self.seed)
        # Agents a gate let through: JuPedSim id to the exit they leave by.
        self._leaving: dict[int, str] = {}
        self._standoff = _standoff(data)
        self._drawn = self._drawn_areas()
        self._add_targets()
        self._speeds = Speeds(data, self._built, self.simulation)
        self._agents: dict[int, _Agent] = {}
        self.agent_ids: dict[int, int] = {}
        self.exits_taken: dict[int, str | None] = {}
        self._evacuated = 0
        self._declared = 0
        self._arrivals = Arrivals(data, float(self.simulation.delta_time()))
        self._start_areas: dict[str, StartArea] = {}
        for area_id in data["start_areas"]:
            self._create_initial(area_id)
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

    def _drawn_areas(self) -> dict[str, dict[str, Any]]:
        """Per waiting waypoint and region, the union of its areas as drawn."""
        drawn: dict[str, dict[str, Any]] = {}
        for name, spec in self._data.get("waypoints", {}).items():
            if not self._holds.waits(name):
                continue
            by_region: dict[str, list] = {}
            for area in spec["areas"]:
                by_region.setdefault(area["region"], []).append(Polygon(area["boundary"]))
            drawn[name] = {region: unary_union(areas) for region, areas in by_region.items()}
        for areas in drawn.values():
            shapely.prepare(list(areas.values()))
        return drawn

    def _areas(self, spec: dict) -> list:
        """The (area, region) pairs of a target, thin areas widened for JuPedSim."""
        cell = jps.FloorfieldOptions().cell_size
        return [
            ([(x, y) for x, y in boundary], self._built.regions[area["region"]])
            for area in spec["areas"]
            for boundary in target_area_boundaries(
                area["boundary"], self._built.polygon(area["region"]), self._standoff, cell
            )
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

    def _create_initial(self, area_id: str) -> None:
        area = self._data["start_areas"][area_id]
        number = initial_number(self._data, area_id, area)
        arrivals = self._arrivals.number(area_id)
        self._declared += number + arrivals
        start = StartArea(self._data, area_id, self._built, self.seed, arrivals)
        self._start_areas[area_id] = start
        positions = start.initial_positions(number)
        draws = start.initial_draws(number)
        moves_at = start.initial_moves(number)
        route_rng = random.Random(stream_seed(self.seed, area_id, "routes"))
        region = self._built.regions[area["region"]]
        for (x, y), draw, moves in zip(positions, draws, moves_at, strict=True):
            location = region.at(float(x), float(y))
            targets = self._choose_targets(area, location, route_rng)
            state = start.state(draw, self._model_params)
            try:
                agent_id = self._add_agent(location, targets, state, draw.radius)
            except jps.SimulationError as error:
                raise ScenarioFormatError(f"start_areas.{area_id}", str(error)) from error
            self._speeds.add(agent_id, draw.speed, moves)

    def _create_arrival(self, area_id: str, index: int, strict: bool) -> bool:
        """Create arrival ``index`` of the start area if it has room for it now."""
        area = self._data["start_areas"][area_id]
        start = self._start_areas[area_id]
        draw = start.arrival_draw(index)
        route_rng = random.Random(stream_seed(self.seed, area_id, f"arrival-route:{index}"))
        route = self._weighted_route(area, route_rng)
        region = self._built.regions[area["region"]]

        def add(position) -> int | None:
            location = region.at(float(position[0]), float(position[1]))
            targets = route or self._nearest_exit(location)
            state = start.state(draw, self._model_params)
            return self._try_add(area_id, location, targets, state, draw.radius)

        agent_id = start.place(add, strict)
        if agent_id is None:
            return False
        self._speeds.add(agent_id, draw.speed, start.arrival_moves(index, self.time))
        return True

    def _try_add(
        self, area_id: str, location, targets: list[str], state, radius: float
    ) -> int | None:
        """Add an arrival; ``None`` if an agent or a wall is too close."""
        try:
            return self._add_agent(location, targets, state, radius)
        except jps.SimulationError as error:
            if "too close to" in str(error):
                return None
            raise ScenarioFormatError(f"start_areas.{area_id}.arrivals", str(error)) from error

    def _choose_targets(self, area: dict, location, rng: random.Random) -> list[str]:
        """The agent's route by weight, or the exit with the lowest travel time."""
        return self._weighted_route(area, rng) or self._nearest_exit(location)

    def _weighted_route(self, area: dict, rng: random.Random) -> list[str]:
        """The targets of a route drawn by weight; empty for an area without routes."""
        if "routes" not in area:
            return []
        items = area["routes"]
        chosen = rng.choices(items, weights=[item["weight"] for item in items])[0]
        return list(self._data["routes"][chosen["route"]]["targets"])

    def _nearest_exit(self, location) -> list[str]:
        exits = list(self._data["exits"])
        travel = self.simulation.travel_time
        return [min(exits, key=lambda name: travel(self._targets[name], location))]

    def _add_agent(self, location, targets: list[str], state, radius: float) -> int:
        """Add the agent; returns its JuPedSim id."""
        agent = self.simulation.add_agent(location, route=self._routes[targets[0]], state=state)
        local_id = len(self.agent_ids) + 1
        self.agent_ids[agent.id] = local_id
        closed = targets[-1] not in self._data.get("exits", {})
        self._agents[agent.id] = _Agent(local_id, targets, radius, closed)
        return agent.id

    # -- stepping -----------------------------------------------------------

    def _handle_events(self) -> None:
        """Count removals, act on targets reached, let held agents go on, create
        due arrivals and set speeds."""
        for removal in self.simulation.removed_agents():
            self._speeds.remove(removal.agent_id)
            agent = self._agents.pop(removal.agent_id)
            gated = self._leaving.pop(removal.agent_id, None)
            self.exits_taken[agent.local_id] = removal.exit.name if removal.exit else gated
            self._evacuated += 1
        for record in self.simulation.reached_targets():
            self._arrive(record)
        self._start_waits()
        for agent_id in self._holds.released(self.time):
            self._release(agent_id)
        if self.time < self._max_time:
            self._arrivals.step(self.time, self._create_arrival)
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
        """Draw the wait and steer the agent into the area it reached."""
        region = self._built.region_ids[record.location.region_id]
        area = self._nearest_area(agent.current, region, record.location)
        room = self._room(area, region, agent.radius)
        point = self._holds.wait(record.agent_id, agent.local_id, agent.current, room)
        if point is None or self._too_thin(area):
            # No agent stands inside the area as drawn: the wait starts now.
            self._holds.begin(record.agent_id, record.time)
        if point is None:
            self._steer(record.agent_id, record.location)  # the area is too narrow for it
            return
        self._steer(record.agent_id, self._built.regions[region].at(*point))

    def _nearest_area(self, name: str, region: str, location) -> dict:
        """The waypoint's area in ``region`` nearest to ``location``."""
        here = Point(location.x, location.y)
        areas = [a for a in self._data["waypoints"][name]["areas"] if a["region"] == region]
        return min(areas, key=lambda a: Polygon(a["boundary"]).distance(here))

    def _room(self, area: dict, region: str, radius: float):
        """Where in ``area`` the agent can stand."""
        walkable = Polygon(area["boundary"]).intersection(self._built.polygon(region))
        return walkable.buffer(-radius)

    def _too_thin(self, area: dict) -> bool:
        """True if JuPedSim gets ``area`` widened: no agent stands inside it."""
        cell = jps.FloorfieldOptions().cell_size
        region = self._built.polygon(area["region"])
        return too_thin(area["boundary"], region, self._standoff, cell)

    def _start_waits(self) -> None:
        """Start the wait of agents now inside their waypoint's area as drawn."""
        for agent_id in self._holds.entering:
            if self._inside(agent_id):
                self._holds.begin(agent_id, self.time)

    def _inside(self, agent_id: int) -> bool:
        location = self.simulation.agent(agent_id).location
        region = self._built.region_ids[location.region_id]
        drawn = self._drawn[self._agents[agent_id].current].get(region)
        return drawn is not None and bool(shapely.contains_xy(drawn, location.x, location.y))

    def _steer(self, agent_id: int, location) -> None:
        self.simulation.agent(agent_id).reroute(steer_to=location)

    def _release(self, agent_id: int) -> None:
        agent = self._agents.get(agent_id)
        if agent is None:
            return
        if agent.current in self._data.get("exits", {}):
            self._leaving[agent_id] = agent.current
            self.simulation.mark_agent_for_removal(self.simulation.agent(agent_id))
            return
        self._advance(agent_id, agent)

    def _advance(self, agent_id: int, agent: _Agent) -> None:
        agent.index += 1
        if agent.index == len(agent.targets) and not agent.closed:
            return  # reached its exit; JuPedSim removes it
        agent.index %= len(agent.targets)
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
        """True once ``max_time`` is reached, or no agent is left and none is to come."""
        if self.time >= self._max_time:
            return True
        return self.simulation.agent_count() == 0 and self._arrivals.outstanding == 0

    @property
    def settled(self) -> bool:
        """True when every agent left is on a closed route and none is to come."""
        on_closed = all(agent.closed for agent in self._agents.values())
        return on_closed and self._arrivals.outstanding == 0

    def counts(self) -> dict[str, int]:
        created = len(self.agent_ids)
        return {
            "declared": self._declared,
            "created": created,
            "evacuated": self._evacuated,
            "remaining": int(self.simulation.agent_count()),
            "arrivals_not_created": self._arrivals.outstanding,
        }

    @property
    def region_names(self) -> dict[int, str]:
        """JuPedSim region id to v3 region or connector id."""
        return dict(self._built.region_ids)

    @property
    def region_heights(self) -> dict[int, Any]:
        """JuPedSim region id to what the trajectory's ``z`` is computed from,
        see :func:`~jupedsim_scenarios.geometry.region_heights`."""
        return region_heights(self._data, self._built.region_ids)

    @property
    def walkable_polygon(self) -> Any:
        """Union of all regions' polygons (connectors by their projection)."""
        return unary_union(list(self._built.polygons.values()))
