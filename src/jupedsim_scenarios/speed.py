"""Speed zones and pre-movement, through one desired speed per agent.

Every agent has its own speed, drawn when it is created. Its desired speed
in JuPedSim is always computed here, from that own speed, whether its
pre-movement time has passed and the factor of the zone it stands in, so
neither effect overwrites the other. Waiting and gates hold agents by
steering them (see :mod:`jupedsim_scenarios.behaviours`), not by speed.

A zone covers its boundary in its region, or the whole region without
one; on a connector that is the agents whose location lies on it. Where
zones overlap, the factor furthest from 1 wins.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from typing import Any

import jupedsim as jps
from shapely.geometry import Polygon

from .format_v3 import ScenarioFormatError
from .geometry import BuiltGeometry

# Elapsed time is a multiple of dt; compare release times with some slack.
_SLACK = 1e-9


def normalize_speed_factor(value: Any) -> float:
    try:
        speed_factor = float(value)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(speed_factor) or speed_factor < 0.0:
        return 1.0
    return min(speed_factor, 3.0)


@dataclass(frozen=True)
class _Zone:
    polygon: Polygon
    region: jps.Region
    factor: float


def _zone(name: str, spec: dict, built: BuiltGeometry, simulation: jps.Simulation) -> _Zone:
    region = built.regions[spec["region"]]
    factor = normalize_speed_factor(spec["speed_factor"])
    if "boundary" not in spec:
        # Only the part inside the region counts, so its holes can be left out.
        return _Zone(Polygon(built.polygon(spec["region"]).exterior), region, factor)
    polygon = Polygon(spec["boundary"])
    try:
        simulation.agents_in_polygon(polygon, region=region)
    except jps.SimulationError as error:
        raise ScenarioFormatError(f"zones.{name}.boundary", str(error)) from error
    return _Zone(polygon, region, factor)


def _stronger(factors: dict[int, float], agent_id: int, factor: float) -> None:
    if abs(factor - 1.0) > abs(factors.get(agent_id, 1.0) - 1.0):
        factors[agent_id] = factor


class Speeds:
    """Own speeds, pending pre-movement and zone factors, keyed by JuPedSim agent id."""

    def __init__(self, data: dict, built: BuiltGeometry, simulation: jps.Simulation) -> None:
        self._simulation = simulation
        zones = [
            _zone(name, spec, built, simulation) for name, spec in data.get("zones", {}).items()
        ]
        self._zones = [zone for zone in zones if zone.factor != 1.0]
        self._own: dict[int, float] = {}
        self._pending: list[tuple[float, int]] = []  # heap of (moves at, agent id)
        self._standing: set[int] = set()
        self._factors: dict[int, float] = {}

    def add(self, agent_id: int, own: float, moves_at: float | None) -> None:
        """An agent of speed ``own`` that stands still until ``moves_at``, if given."""
        self._own[agent_id] = own
        if moves_at is None:
            return
        heapq.heappush(self._pending, (moves_at, agent_id))
        self._standing.add(agent_id)
        self._write(agent_id)

    def remove(self, agent_id: int) -> None:
        self._own.pop(agent_id, None)
        self._standing.discard(agent_id)
        self._factors.pop(agent_id, None)

    def update(self, time: float) -> None:
        """Release agents whose pre-movement is over and follow agents into and out of zones."""
        changed = self._released(time)
        if self._zones:
            changed |= self._rezone()
        for agent_id in changed:
            self._write(agent_id)

    def _released(self, time: float) -> set[int]:
        done = set()
        while self._pending and self._pending[0][0] <= time + _SLACK:
            _, agent_id = heapq.heappop(self._pending)
            self._standing.discard(agent_id)
            done.add(agent_id)
        return done

    def _rezone(self) -> set[int]:
        """Agents whose zone factor changed since the last step."""
        factors: dict[int, float] = {}
        for zone in self._zones:
            for agent in self._simulation.agents_in_polygon(zone.polygon, region=zone.region):
                _stronger(factors, agent.id, zone.factor)
        before, self._factors = self._factors, factors
        return {
            agent_id
            for agent_id in before.keys() | factors.keys()
            if before.get(agent_id) != factors.get(agent_id)
        }

    def _write(self, agent_id: int) -> None:
        own = self._own.get(agent_id)
        if own is None:
            return  # the agent has left
        speed = 0.0 if agent_id in self._standing else own * self._factors.get(agent_id, 1.0)
        self._simulation.agent(agent_id).state.desired_speed = speed
