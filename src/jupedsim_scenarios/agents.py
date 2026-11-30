"""Who the agents of a start area are, and where they are placed.

A start area draws each agent's radius, desired speed and the per-agent
model fields of its profile, and its pre-movement time. Gaussian draws of
a model field are clipped to the range the model accepts. Initial agents
are drawn together; an arrival is drawn from a stream of its own, seeded
from its place in the area's arrival queue, so a blocked arrival keeps
its values and the draws never depend on JuPedSim's agent ids.

Arrivals are placed on candidate positions spread over the area once.
Each attempt tries a few candidates from a cursor that moves on, so a
crowded area costs a bounded number of rejected placements per step; a
strict arrival tries every candidate before the run fails.
"""

from __future__ import annotations

import math
import re
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace

import jupedsim as jps
import numpy as np
from jupedsim.distributions import AgentNumberError
from shapely.geometry import Polygon

from .agent_parameters import (
    FIELD_BOUNDS,
    OVERRIDES_KEY,
    PER_AGENT_FIELDS,
    Bound,
    _bound_problem,
    create_agent_state,
)
from .format_v3 import ScenarioFormatError, validate
from .geometry import BuiltGeometry, area_of
from .model import ENGINE_MODEL_NAMES, _translate_model, model_section
from .placement import _distribute_positions_by_number, _distribute_positions_until_filled
from .population import (
    GROUPS_KEY,
    PROFILE_FIELDS,
    _complete_profile,
    _get_max_agent_radius,
    _percentages,
    _sample_agent_values_with_profiles,
    resolve_groups,
    sample_flow_arrival_with_profile,
)
from .premovement import sample_premovement

# Candidate positions a non-strict arrival tries per step.
_TRIES = 8
# Random placements of an initial population, each from its own seed.
_PLACEMENT_TRIES = 5
GCFM = "GeneralizedCentrifugalForceModel"


def stream_seed(seed: int, area_id: str, purpose: str) -> int:
    """Seed of one random stream of a start area, independent of the others."""
    return (seed + zlib.crc32(f"{area_id}:{purpose}".encode())) % (2**31)


def _placed_count(error: AgentNumberError) -> int | None:
    """How many agents the failed placement of ``error`` could place, if it says."""
    found = re.search(r"Only (\d+) of", str(error.message))
    return int(found.group(1)) if found else None


def _not_placed(placed: list[int | None], number: int) -> str:
    """The message for a start area whose ``number`` agents did not fit.

    ``placed`` holds what each try placed, ``None`` where JuPedSim's error
    did not say; the count is left out if no try said.
    """
    advice = "enlarge the start area or lower the number of agents"
    known = [count for count in placed if count is not None]
    if not known:
        return f"the {number} agents could not be placed; {advice}"
    return f"only {max(known)} of {number} agents could be placed; {advice}"


def _check_range(path: str, model_type: str, field: str, value: float) -> None:
    """``value`` of a per-agent model field lies in the range the model accepts."""
    bound = FIELD_BOUNDS[ENGINE_MODEL_NAMES[model_type]].get(field)
    problem = None if bound is None else _bound_problem(value, bound, bound.lo)
    if problem is not None:
        raise ScenarioFormatError(path, f"{problem} {field} of {model_type}")


def _check_profile_field(path: str, model_type: str, field: str, dist: dict) -> None:
    """A profile field is a per-agent field of the model, its mean in the model's range."""
    home = model_section(ENGINE_MODEL_NAMES[model_type], field)
    if home == "parameters":
        message = f"is a model-level parameter of {model_type}; it cannot vary per agent"
        raise ScenarioFormatError(path, message)
    if home is None:
        raise ScenarioFormatError(path, f"is not a per-agent field of {model_type}")
    _check_range(path, model_type, field, dist["mean"])


def check_agent_fields(data: dict) -> None:
    """Per-agent model fields of agent_defaults and profiles, by name and range.

    A gaussian is checked by its mean; its draws are clipped to the range.
    """
    model_type = data["model"]["type"]
    defaults = data["model"].get("agent_defaults", {})
    for field, value in defaults.items():
        _check_range(f"model.agent_defaults.{field}", model_type, field, value)
    for name, profile in data.get("agent_profiles", {}).items():
        for field, dist in profile.items():
            _check_profile_field(f"agent_profiles.{name}.{field}", model_type, field, dist)
    if model_type == GCFM:
        _check_b_pair(data, defaults)


def _b_defaults(defaults: dict) -> dict[str, float]:
    """GCFM's b_min and b_max from agent_defaults, else the model's fallback."""
    return {f: defaults.get(f, PER_AGENT_FIELDS[GCFM][f][1]) for f in ("b_min", "b_max")}


def _check_b_pair(data: dict, defaults: dict) -> None:
    """GCFM's b_max is at least b_min for every pair an agent can get.

    A profile's pair takes a field it leaves out from agent_defaults, else
    the model's fallback; the pair of agent_defaults alone applies to a
    start area without profiles. The error names the field of the entry
    that sets the pair.
    """
    base = _b_defaults(defaults)
    entries = []
    if any("profiles" not in area for area in data["start_areas"].values()):
        entries.append(("model.agent_defaults", base, defaults))
    for name, profile in data.get("agent_profiles", {}).items():
        own = {f: profile[f]["mean"] for f in base if f in profile}
        path = f"agent_profiles.{name}" if own else "model.agent_defaults"
        entries.append((path, {**base, **own}, own or defaults))
    for path, pair, own in entries:
        if pair["b_max"] < pair["b_min"]:
            field = "b_max" if "b_max" in own else "b_min"
            message = f"b_max {pair['b_max']!r} is below b_min {pair['b_min']!r} of {GCFM}"
            raise ScenarioFormatError(f"{path}.{field}", message)


def checked_model(data: dict) -> dict:
    """Validate a v3 document and its per-agent model fields; returns the
    model settings the run is set up with."""
    validate(data)
    check_agent_fields(data)
    return _translate_model(data)


def validate_agent_parameters(data: dict) -> None:
    """Check a v3 document's per-agent model fields as the set-up of a run does.

    The document is validated first, so a file of the old format raises the
    error loading gives. Each field of ``model.agent_defaults`` and of every
    profile must belong to the model and, as a constant or a mean, lie in the
    range the model accepts. Raises :class:`ScenarioFormatError` with the path.
    """
    checked_model(data)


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


def initial_number(data: dict, area_id: str, area: dict) -> int:
    """Agents the start area holds at time zero."""
    initial = area.get("initial")
    if initial is None:
        return 0
    if "number" in initial:
        return int(initial["number"])
    number = round(initial["density"] * area_of(data, area["region"], area["boundary"]))
    if number == 0:
        raise ScenarioFormatError(
            f"start_areas.{area_id}.initial.density", "gives no agents for this start area"
        )
    return number


def _model_fields(data: dict, profile: str | None) -> dict[str, dict]:
    """The per-agent model fields a profile sets, with their distributions."""
    if profile is None:
        return {}
    spec = data["agent_profiles"][profile]
    return {field: dist for field, dist in spec.items() if field not in PROFILE_FIELDS}


def _clip(value: float, bound: Bound | None) -> float:
    """``value`` inside ``bound``; an open edge is approached from inside."""
    if bound is None:
        return value
    if bound.lo is not None:
        value = max(value, math.nextafter(bound.lo, math.inf) if bound.lo_open else bound.lo)
    if bound.hi is not None:
        value = min(value, math.nextafter(bound.hi, -math.inf) if bound.hi_open else bound.hi)
    return value


def _field_value(dist: dict, bound: Bound | None, rng: np.random.RandomState) -> float:
    """A constant passes unchanged; a gaussian draw is clipped to the model's bounds."""
    mean = float(dist["mean"])
    if dist["distribution"] != "gaussian" or not dist.get("std"):
        return mean
    return _clip(float(rng.normal(mean, float(dist["std"]))), bound)


def _b_pair(fields: dict[str, float], base: dict[str, float]) -> dict[str, float]:
    """An agent's GCFM fields with b_max at least b_min: the larger of the two."""
    if "b_min" not in fields and "b_max" not in fields:
        return fields
    pair = {**base, **fields}
    if pair["b_max"] >= pair["b_min"]:
        return fields
    return {**fields, "b_max": pair["b_min"]}


@dataclass(frozen=True)
class Draw:
    """The values one agent is created with."""

    radius: float
    speed: float
    fields: dict[str, float]


class StartArea:
    """The draws and placements of one start area."""

    def __init__(
        self, data: dict, area_id: str, built: BuiltGeometry, seed: int, number: int
    ) -> None:
        self._data = data
        self._id = area_id
        self._area = data["start_areas"][area_id]
        self._seed = seed
        self._engine_type = ENGINE_MODEL_NAMES[data["model"]["type"]]
        self._params = _sampling_params(data, area_id, self._area)
        self._spawn_area = Polygon(self._area["boundary"]).intersection(
            built.polygon(self._area["region"])
        )
        self._candidates: list | None = None
        self._cursor = 0
        self._arrival_moves = self._premovement("arrivals", number)

    def _stream(self, purpose: str) -> int:
        return stream_seed(self._seed, self._id, purpose)

    def _radius(self) -> float:
        return _get_max_agent_radius(self._params)

    def _spread(self, place: Callable[[float], list]) -> list:
        try:
            return place(self._radius())
        except (ValueError, jps.SimulationError) as error:
            raise ScenarioFormatError(f"start_areas.{self._id}", str(error)) from error

    # -- initial agents ---------------------------------------------------

    def initial_positions(self, number: int) -> list:
        return self._spread(lambda r: self._place_initial(number, r))

    def _place_initial(self, number: int, radius: float) -> list:
        """Random placements from further seeds until one places every agent."""
        placed: list[int | None] = []
        for attempt in range(_PLACEMENT_TRIES):
            purpose = "placement" if attempt == 0 else f"placement:{attempt}"
            try:
                return _distribute_positions_by_number(
                    self._spawn_area, number, 2 * radius, radius, self._stream(purpose)
                )
            except AgentNumberError as error:
                placed.append(_placed_count(error))
        raise ValueError(_not_placed(placed, number))

    def initial_draws(self, number: int) -> list[Draw]:
        rng = np.random.RandomState(self._stream("profiles"))
        radii, speeds, profiles = _sample_agent_values_with_profiles(self._params, number, rng)
        field_rng = np.random.RandomState(self._stream("fields:initial"))
        return [
            self._draw(radius, speed, profile, field_rng)
            for radius, speed, profile in zip(radii, speeds, profiles, strict=True)
        ]

    def initial_moves(self, number: int) -> list[float | None]:
        return self._premovement("initial", number)

    # -- arrivals ---------------------------------------------------------

    def arrival_draw(self, index: int) -> Draw:
        rng = np.random.RandomState(self._stream(f"arrival:{index}"))
        radius, speed, profile = sample_flow_arrival_with_profile(self._params, rng)
        return self._draw(radius, speed, profile, rng)

    def arrival_moves(self, index: int, created: float) -> float | None:
        """When arrival ``index``, created at ``created``, may start to move."""
        wait = self._arrival_moves[index]
        return None if wait is None else created + wait

    def place(self, add: Callable[[tuple], int | None], strict: bool) -> int | None:
        """Try candidates from the cursor with ``add``; returns the agent id or ``None``."""
        if self._candidates is None:
            self._candidates = self._spread(
                lambda r: _distribute_positions_until_filled(
                    self._spawn_area, 2 * r, r, self._stream("placement:arrivals")
                )
            )
        count = len(self._candidates)
        if count == 0:
            raise ScenarioFormatError(f"start_areas.{self._id}", "has no room for an arrival")
        tries = count if strict else min(_TRIES, count)
        for j in range(tries):
            index = (self._cursor + j) % count
            agent_id = add(self._candidates[index])
            if agent_id is not None:
                self._cursor = index + 1
                return agent_id
        self._cursor += tries
        return None

    # -- shared -----------------------------------------------------------

    def _draw(self, radius, speed, profile: str | None, rng: np.random.RandomState) -> Draw:
        bounds = FIELD_BOUNDS.get(self._engine_type, {})
        fields = {
            field: _field_value(dist, bounds.get(field), rng)
            for field, dist in _model_fields(self._data, profile).items()
        }
        if self._data["model"]["type"] == GCFM:
            fields = _b_pair(fields, _b_defaults(self._data["model"].get("agent_defaults", {})))
        return Draw(float(radius), float(speed), fields)

    def state(self, draw: Draw, model_params: SimpleNamespace):
        """The JuPedSim agent state of a draw."""
        params = {
            "radius": draw.radius,
            "v0": draw.speed,
            OVERRIDES_KEY: {self._engine_type: draw.fields},
        }
        return create_agent_state(self._engine_type, params, model_params)

    def _premovement(self, kind: str, number: int) -> list[float | None]:
        """Pre-movement time of each agent of ``kind``; ``None`` without pre-movement."""
        spec = self._area.get("premovement")
        if spec is None:
            return [None] * number
        seed = self._seed if spec.get("seed") is None else int(spec["seed"])
        stream = stream_seed(seed, self._id, f"premovement:{kind}")
        return list(sample_premovement(spec["distribution"], spec["a"], spec["b"], number, stream))
