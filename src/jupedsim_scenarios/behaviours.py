"""Waiting and throughput limits at targets, on top of native JuPedSim routes.

The engine owns the simulation and the agents. This module keeps the wait
timers and the gate queues: the engine tells it when an agent arrives at a
target that holds agents, steers the agent where it says, and asks it every
step which agents may go on.

A wait lasts a time sampled per agent and visit when the agent reaches the
waypoint; it starts once the engine reports the agent inside the area. A gate admits agents first in, first out, on
average one every ``1 / max_throughput`` seconds.
"""

from __future__ import annotations

import math
import random
import zlib
from collections import Counter, deque
from dataclasses import dataclass, field

from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

# Lowest gaussian wait in seconds, as the library has always used.
WAIT_FLOOR = 0.1
# Candidate hold points drawn per arrival; the one furthest from the
# points of the agents already waiting there is taken.
_CANDIDATES = 8
_POINT_TRIES = 100
# Elapsed time is a multiple of dt; compare release times with some slack.
_SLACK = 1e-9


def wait_seed(seed: int, local_id: int, visit: int) -> int:
    """Seed of the stream for one agent's visit to a waiting waypoint."""
    return (seed + zlib.crc32(f"wait:{local_id}:{visit}".encode())) % (2**31)


def sample_wait(spec: dict, rng: random.Random) -> float:
    """Waiting time in seconds; a constant wait takes no draw from ``rng``."""
    mean = float(spec["mean"])
    if spec["distribution"] != "gaussian":
        return max(0.0, mean)
    return max(WAIT_FLOOR, rng.gauss(mean, float(spec.get("std", 0.0))))


def _random_point(room: BaseGeometry, rng: random.Random) -> tuple[float, float]:
    minx, miny, maxx, maxy = room.bounds
    for _ in range(_POINT_TRIES):
        x, y = rng.uniform(minx, maxx), rng.uniform(miny, maxy)
        if room.contains(Point(x, y)):
            return x, y
    point = room.representative_point()
    return point.x, point.y


def _gap(point: tuple[float, float], taken: list[tuple[float, float]]) -> float:
    return min((math.dist(point, other) for other in taken), default=math.inf)


def hold_point(
    room: BaseGeometry, taken: list[tuple[float, float]], rng: random.Random
) -> tuple[float, float] | None:
    """A point in ``room`` away from the ``taken`` ones, or ``None`` if it is empty."""
    if room.is_empty:
        return None
    candidates = [_random_point(room, rng) for _ in range(_CANDIDATES)]
    return max(candidates, key=lambda point: _gap(point, taken))


@dataclass
class _Gate:
    interval: float
    queue: deque[int] = field(default_factory=deque)
    next_release: float = 0.0


class Holds:
    """Wait timers and gate queues of one run, keyed by JuPedSim agent id."""

    def __init__(self, data: dict, seed: int) -> None:
        self._seed = seed
        waypoints = data.get("waypoints", {})
        self._waits = {
            name: spec["waiting_time"] for name, spec in waypoints.items() if "waiting_time" in spec
        }
        self._gates = {
            name: _Gate(1.0 / float(spec["max_throughput"]))
            for section in ("exits", "waypoints")
            for name, spec in data.get(section, {}).items()
            if "max_throughput" in spec
        }
        self._visits: Counter[int] = Counter()
        # Waits drawn for agents that are not inside the area yet.
        self._durations: dict[int, float] = {}
        self._release_at: dict[int, float] = {}
        self._points: dict[int, tuple[str, tuple[float, float]]] = {}

    def gated(self, name: str) -> bool:
        return name in self._gates

    def waits(self, name: str) -> bool:
        return name in self._waits

    def queue(self, agent_id: int, name: str) -> None:
        """The agent joins the queue of the gate of target ``name``."""
        self._gates[name].queue.append(agent_id)

    def wait(
        self, agent_id: int, local_id: int, name: str, room: BaseGeometry
    ) -> tuple[float, float] | None:
        """Draw the agent's wait at ``name``; returns where it waits, if it fits.

        The wait starts at :meth:`begin`.
        """
        visit = self._visits[local_id]
        self._visits[local_id] += 1
        rng = random.Random(wait_seed(self._seed, local_id, visit))
        self._durations[agent_id] = sample_wait(self._waits[name], rng)
        taken = [point for held_at, point in self._points.values() if held_at == name]
        point = hold_point(room, taken, rng)
        if point is not None:
            self._points[agent_id] = (name, point)
        return point

    def begin(self, agent_id: int, time: float) -> None:
        """Start the agent's drawn wait at ``time``."""
        self._release_at[agent_id] = time + self._durations.pop(agent_id)

    @property
    def entering(self) -> list[int]:
        """Agents with a drawn wait that has not started."""
        return list(self._durations)

    def released(self, time: float) -> list[int]:
        """Agents whose wait is over or whom their gate lets through now."""
        done = [agent for agent, due in self._release_at.items() if due <= time + _SLACK]
        for agent in done:
            del self._release_at[agent]
            self._points.pop(agent, None)
        for gate in self._gates.values():
            done.extend(_let_through(gate, time))
        return done


def _let_through(gate: _Gate, time: float) -> list[int]:
    """The agents ``gate`` lets through at ``time``.

    Releases follow a schedule one interval apart while agents queue, so
    the limit holds on average and several agents pass in one step when
    the interval is shorter than it. An idle gate restarts the schedule
    at the next agent and banks no releases.
    """
    if not gate.queue:
        gate.next_release = max(gate.next_release, time)
        return []
    passed = []
    while gate.queue and time + _SLACK >= gate.next_release:
        passed.append(gate.queue.popleft())
        gate.next_release += gate.interval
    return passed
