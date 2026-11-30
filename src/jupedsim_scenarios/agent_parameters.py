"""Per-agent parameter fields, their settings keys, bounds, overrides and states.

The ``params`` of :func:`create_agent_state` may carry
``agent_parameter_overrides``, shaped
``{"<model_type>": {"<jupedsim_field>": <number>}}``. Only the entry for the
active model applies; absent means the agent takes the global settings.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass

import jupedsim as jps
import numpy as np

OVERRIDES_KEY = "agent_parameter_overrides"

# Per-agent CollisionFreeSpeedModelV3 fields read from ``v3_<field>`` settings;
# defaults equal JuPedSim's own dataclass defaults.
_V3_AGENT_DEFAULTS = {
    "time_gap": 1.0,
    "strength_neighbor_repulsion": 8.0,
    "range_neighbor_repulsion": 0.1,
    "strength_geometry_repulsion": 5.0,
    "range_geometry_repulsion": 0.02,
    "range_x_scale": 20.0,
    "range_y_scale": 8.0,
    "theta_max_upper_bound": 1.57,
    "agent_buffer": 0.0,
}

# Per-agent AnticipationVelocityModel fields read from ``avm_<field>`` settings.
_AVM_AGENT_DEFAULTS = {
    "time_gap": 1.06,
    "strength_neighbor_repulsion": 8.0,
    "range_neighbor_repulsion": 0.1,
    "wall_buffer_distance": 0.1,
}

# model -> field -> (settings keys in precedence order, fallback when unset).
PER_AGENT_FIELDS: dict[str, dict[str, tuple[tuple[str, ...], float]]] = {
    "CollisionFreeSpeedModel": {
        "time_gap": (("csm_time_gap",), 1.0),
    },
    "CollisionFreeSpeedModelV2": {
        "time_gap": (("time_gap",), 1.0),
        "strength_neighbor_repulsion": (("strength_neighbor_repulsion",), 2.6),
        "range_neighbor_repulsion": (("range_neighbor_repulsion",), 0.1),
        "strength_geometry_repulsion": (("v2_strength_geometry_repulsion",), 5.0),
        "range_geometry_repulsion": (("v2_range_geometry_repulsion",), 0.02),
        # 0 keeps the isotropic repulsion the other V2 defaults were chosen for.
        "neighbor_repulsion_anisotropy": (("v2_neighbor_repulsion_anisotropy",), 0.0),
    },
    "CollisionFreeSpeedModelV3": {
        field: ((f"v3_{field}",), default) for field, default in _V3_AGENT_DEFAULTS.items()
    },
    "AnticipationVelocityModel": {
        **{field: ((f"avm_{field}",), default) for field, default in _AVM_AGENT_DEFAULTS.items()},
        "anticipation_time": (("anticipation_time", "T"), 1.0),
        "reaction_time": (("reaction_time", "s0"), 0.3),
    },
    "GeneralizedCentrifugalForceModel": {
        "mass": (("mass",), 80.0),
        "tau": (("tau",), 0.5),
        "a_v": (("a_v",), 1.0),
        "a_min": (("a_min",), 0.2),
        "b_min": (("b_min",), 0.2),
        "b_max": (("b_max",), 0.4),
    },
    "SocialForceModel": {
        "reaction_time": (("relaxation_time",), 0.5),
        "agent_scale": (("agent_strength",), 2000),
        "force_distance": (("agent_range",), 0.08),
        "mass": (("mass",), 80.0),
        "obstacle_scale": (("sfm_obstacle_scale",), 2000),
    },
    "WarpDriverModel": {},
}


@dataclass(frozen=True)
class Bound:
    """Closed or open interval; ``None`` means unbounded on that side."""

    lo: float | None
    hi: float | None
    lo_open: bool
    hi_open: bool


_TIME_GAP = Bound(0.1, 10, False, False)
_NON_NEGATIVE = Bound(0, None, False, False)
_POSITIVE = Bound(0, None, True, False)
_V3_MIN_RANGE = Bound(0.01, None, False, False)

# JuPedSim v1.4.2 CheckModelConstraint, plus library bounds for divisors and
# quantities that cannot be negative. The cross-field GCFM rule
# b_max >= b_min is checked by agents.check_agent_fields.
FIELD_BOUNDS: dict[str, dict[str, Bound]] = {
    "CollisionFreeSpeedModel": {
        "time_gap": _TIME_GAP,
    },
    "CollisionFreeSpeedModelV2": {
        "time_gap": _TIME_GAP,
        "strength_neighbor_repulsion": _NON_NEGATIVE,
        "range_neighbor_repulsion": _POSITIVE,
        "strength_geometry_repulsion": _NON_NEGATIVE,
        "range_geometry_repulsion": _POSITIVE,
        "neighbor_repulsion_anisotropy": Bound(0, 1, False, False),
    },
    "CollisionFreeSpeedModelV3": {
        "time_gap": _TIME_GAP,
        "strength_neighbor_repulsion": _NON_NEGATIVE,
        "range_neighbor_repulsion": _V3_MIN_RANGE,
        "strength_geometry_repulsion": _NON_NEGATIVE,
        "range_geometry_repulsion": _V3_MIN_RANGE,
        "range_x_scale": _V3_MIN_RANGE,
        "range_y_scale": _V3_MIN_RANGE,
        "theta_max_upper_bound": Bound(0, math.pi, False, False),
        "agent_buffer": Bound(0, 100, False, False),
    },
    "AnticipationVelocityModel": {
        "time_gap": Bound(0, 10, True, False),
        "strength_neighbor_repulsion": Bound(0, 20, False, False),
        "range_neighbor_repulsion": Bound(0, 5, True, False),
        "wall_buffer_distance": Bound(0, 1, False, False),
        "anticipation_time": Bound(0, 5, False, False),
        "reaction_time": Bound(0, 1, True, False),
    },
    "GeneralizedCentrifugalForceModel": {
        "mass": Bound(1, 100, False, False),
        "tau": Bound(0.1, 10, False, False),
        "a_v": Bound(0, 10, False, False),
        "a_min": Bound(0.1, 1, False, False),
        "b_min": Bound(0.1, 1, False, False),
        "b_max": Bound(None, 2, False, False),
    },
    "SocialForceModel": {
        "reaction_time": _POSITIVE,
        "agent_scale": _NON_NEGATIVE,
        "force_distance": _POSITIVE,
        "mass": _POSITIVE,
        "obstacle_scale": _NON_NEGATIVE,
    },
    "WarpDriverModel": {},
}


def active_overrides(params: dict, model_type: str) -> dict[str, float]:
    """Return the area's overrides for ``model_type``; ``{}`` when absent."""
    overrides = params.get(OVERRIDES_KEY) or {}
    return dict(overrides.get(model_type) or {})


def _first_set(global_params, names, default):
    """Return the first attribute in ``names`` present on ``global_params``."""
    for name in names:
        value = getattr(global_params, name, None)
        if value is not None:
            return value
    return default


def create_agent_state(model_type: str, params: dict, global_params=None):
    """Create the per-agent model state for the scenario's model type.

    ``model_type`` is the internal model name; the JuPedSim class behind it
    is chosen here. ``global_params`` carries the model's settings keys.
    """
    radius = params.get("radius", 0.2)

    if model_type == "CollisionFreeSpeedModel":
        csm_params = {
            "radius": radius,
            "desired_speed": params.get("v0", 1.2),
            "time_gap": getattr(global_params, "csm_time_gap", 1.0),
        }
        csm_params.update(active_overrides(params, model_type))
        return jps.CollisionFreeSpeedModelTordeux2016State(**csm_params)

    elif model_type == "CollisionFreeSpeedModelV2":
        v2_params = {
            "radius": radius,
            "desired_speed": params.get("v0", 1.2),
            "time_gap": getattr(global_params, "time_gap", 1.0),
        }
        for field, (keys, default) in PER_AGENT_FIELDS[model_type].items():
            if field != "time_gap":
                v2_params[field] = _first_set(global_params, keys, default)
        v2_params.update(active_overrides(params, model_type))
        return jps.CollisionFreeSpeedModelState(**v2_params)

    elif model_type == "CollisionFreeSpeedModelV3":
        v3_params = {"radius": radius, "desired_speed": params.get("v0", 1.2)}
        for field, default in _V3_AGENT_DEFAULTS.items():
            v3_params[field] = getattr(global_params, f"v3_{field}", default)
        v3_params.update(active_overrides(params, model_type))
        return jps.MotivationCollisionFreeSpeedModelState(**v3_params)

    elif model_type == "WarpDriverModel":
        return jps.WarpDriverModelState(radius=radius, desired_speed=params.get("v0", 1.2))

    elif model_type == "GeneralizedCentrifugalForceModel":
        gcfm_params = {
            "desired_speed": params.get("v0", 1.2),
            "mass": getattr(global_params, "mass", 80.0) if global_params else 80.0,
            "tau": getattr(global_params, "tau", 0.5) if global_params else 0.5,
            "a_v": getattr(global_params, "a_v", 1.0) if global_params else 1.0,
            "a_min": getattr(global_params, "a_min", 0.2) if global_params else 0.2,
            "b_min": getattr(global_params, "b_min", 0.2) if global_params else 0.2,
            "b_max": getattr(global_params, "b_max", 0.4) if global_params else 0.4,
        }
        gcfm_params.update(active_overrides(params, model_type))
        return jps.GeneralizedCentrifugalForceModelState(**gcfm_params)

    elif model_type == "SocialForceModel":
        sfm_params = {"radius": radius}
        sfm_params["desired_speed"] = params.get("v0", 0.8)
        sfm_params["reaction_time"] = (
            getattr(global_params, "relaxation_time", 0.5) if global_params else 0.5
        )
        sfm_params["agent_scale"] = (
            getattr(global_params, "agent_strength", 2000) if global_params else 2000
        )
        sfm_params["force_distance"] = (
            getattr(global_params, "agent_range", 0.08) if global_params else 0.08
        )
        sfm_params["mass"] = getattr(global_params, "mass", 80.0) if global_params else 80.0
        sfm_params["obstacle_scale"] = (
            getattr(global_params, "sfm_obstacle_scale", 2000) if global_params else 2000
        )
        sfm_params.update(active_overrides(params, model_type))
        return jps.SocialForceModelState(**sfm_params)

    elif model_type == "AnticipationVelocityModel":
        avm_params = {"radius": radius, "desired_speed": params.get("v0", 1.2)}
        for field, default in _AVM_AGENT_DEFAULTS.items():
            avm_params[field] = getattr(global_params, f"avm_{field}", default)
        # JuPedSim names win over the app's T / s0 spellings.
        avm_params["anticipation_time"] = _first_set(global_params, ("anticipation_time", "T"), 1.0)
        avm_params["reaction_time"] = _first_set(global_params, ("reaction_time", "s0"), 0.3)
        avm_params.update(active_overrides(params, model_type))
        return jps.AnticipationVelocityModelState(**avm_params)

    else:
        # Fallback to CollisionFreeSpeedModel
        return jps.CollisionFreeSpeedModelTordeux2016State(
            radius=radius, desired_speed=params.get("v0", 1.2)
        )


def _is_number(value) -> bool:
    """A finite real number (numpy scalars included), never a boolean."""
    return (
        isinstance(value, numbers.Real)
        and not isinstance(value, (bool, np.bool_))
        and math.isfinite(value)
    )


def precedence_warning(settings_key: str, field: str, labels: list[str]) -> str:
    """Message for a changed default that overriding spawn areas ignore."""
    return (
        f"{settings_key} changes the default of {field}; spawn areas that "
        f"override it keep their value: {', '.join(labels)}"
    )


def _format_bound(bound: Bound, lo: float | None) -> str:
    left = "(" if bound.lo_open else "["
    right = ")" if bound.hi_open else "]"
    lo_text = "-inf" if lo is None else f"{lo:g}"
    hi_text = "inf" if bound.hi is None else f"{bound.hi:g}"
    return f"{left}{lo_text}, {hi_text}{right}"


def _bound_problem(value, bound: Bound, lo: float | None) -> str | None:
    """Return why ``value`` breaks ``bound`` (lower edge ``lo``), or ``None``."""
    if not _is_number(value) or not math.isfinite(value):
        return f"needs a finite number, got {value!r}, for"
    too_low = lo is not None and (value <= lo if bound.lo_open else value < lo)
    too_high = bound.hi is not None and (value >= bound.hi if bound.hi_open else value > bound.hi)
    if too_low or too_high:
        return f"value {value!r} is outside {_format_bound(bound, lo)} for"
    return None
