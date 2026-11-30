"""When the arrivals of start areas are due, and which one comes next.

A window ``{start, end, number, strict?}`` is half-open, ``[start, end)``;
arrival ``k`` of it is due at ``start + k * (end - start) / number``. The
arrivals of a start area form one queue in due order. Every step, the
engine is asked to create the first waiting arrival of each area whose due
time has come; a blocked arrival waits, and those behind it keep their due
times. A strict arrival still waiting after the first step at or after its
due time stops the run.

This module keeps the queues; the engine places the agents.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .format_v3 import ScenarioFormatError

# Elapsed time is a multiple of dt; compare due times with some slack.
_SLACK = 1e-9


def _window_arrivals(window: dict) -> list[tuple[float, bool]]:
    """(due time, strict) of the arrivals of one window, evenly spaced from its start."""
    start = window["start"]
    spacing = (window["end"] - start) / window["number"]
    strict = bool(window.get("strict"))
    return [(start + k * spacing, strict) for k in range(window["number"])]


def _schedule(windows: list[dict]) -> list[tuple[float, bool]]:
    """(due time, strict) of every arrival of all windows, sorted by due time."""
    arrivals = [a for window in windows for a in _window_arrivals(window)]
    return sorted(arrivals, key=lambda arrival: arrival[0])


def arrival_times(windows: list[dict]) -> list[float]:
    """Due time of every arrival of ``windows``, in due order."""
    return [due for due, _ in _schedule(windows)]


def _require_strict_spacing(path: str, windows: list[dict], dt: float) -> None:
    """Reject a strict window whose arrivals are due more often than once a step.

    At most one agent per start area is created in a step, so such a window
    can never be met. A window that is not strict is never rejected: its
    arrivals wait.
    """
    for i, window in enumerate(windows):
        spacing = (window["end"] - window["start"]) / window["number"]
        if window.get("strict") and spacing < dt - _SLACK:
            raise ScenarioFormatError(
                f"{path}[{i}]",
                f"strict window [{window['start']}, {window['end']}) spaces its "
                f"{window['number']} arrivals {spacing:.4g} s apart, below the time step "
                f"dt={dt} s; at most one agent is created per step. Lower the number, "
                "widen the window or drop strict",
            )


@dataclass
class _Queue:
    due: list[float]
    strict: list[bool]
    created: int = 0

    def next_due(self, time: float) -> int | None:
        """Index of the first waiting arrival if its due time has come."""
        if self.created == len(self.due) or self.due[self.created] > time + _SLACK:
            return None
        return self.created

    def strict_overdue(self, time: float) -> bool:
        """True if a strict arrival due by ``time`` is still waiting."""
        for i in range(self.created, len(self.due)):
            if self.due[i] > time + _SLACK:
                return False
            if self.strict[i]:
                return True
        return False


# Creates arrival ``index`` of start area ``area_id``; ``strict`` asks for
# every placement to be tried. Returns whether the agent was created.
Create = Callable[[str, int, bool], bool]


class Arrivals:
    """The arrival queues of every start area with arrivals."""

    def __init__(self, data: dict, dt: float) -> None:
        self._queues: dict[str, _Queue] = {}
        for area_id, area in data["start_areas"].items():
            if "arrivals" not in area:
                continue
            _require_strict_spacing(f"start_areas.{area_id}.arrivals", area["arrivals"], dt)
            schedule = _schedule(area["arrivals"])
            self._queues[area_id] = _Queue([d for d, _ in schedule], [s for _, s in schedule])

    def number(self, area_id: str) -> int:
        """How many arrivals the start area declares."""
        queue = self._queues.get(area_id)
        return 0 if queue is None else len(queue.due)

    @property
    def outstanding(self) -> int:
        """Declared arrivals not created yet."""
        return sum(len(queue.due) - queue.created for queue in self._queues.values())

    def step(self, time: float, create: Create) -> None:
        """Create at most one due arrival per start area, then check strict ones."""
        for area_id, queue in self._queues.items():
            index = queue.next_due(time)
            if index is not None and create(area_id, index, queue.strict[index]):
                queue.created += 1
            if queue.strict_overdue(time):
                raise RuntimeError(
                    f"start_areas.{area_id}: at time {time:.2f}s: a strict arrival is not "
                    "created at its due time; the start area has no room for it or "
                    "earlier arrivals still wait"
                )
