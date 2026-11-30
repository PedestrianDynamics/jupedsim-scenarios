"""The JuPedSim model of a scenario: its name, its parameters and its construction.

A v3 document names a model by its JuPedSim class and its parameters by
their JuPedSim names. Internally a model goes by the names of the earlier
library versions (:data:`ENGINE_MODEL_NAMES`), and each parameter by a
settings key (:func:`model_keys`): the builders below and
:func:`~jupedsim_scenarios.agent_parameters.create_agent_state` read those.
"""

from __future__ import annotations

from typing import Any

import jupedsim as jps

from .agent_parameters import PER_AGENT_FIELDS
from .format_v3 import ScenarioFormatError
from .population import PROFILE_FIELDS

# v3 model name -> internal model name.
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
        raise ScenarioFormatError(path, f"not a parameter of {model_type}")
    if home != section:
        kind = "a per-agent field" if home == "agent_defaults" else "a model-level parameter"
        raise ScenarioFormatError(path, f"is {kind} of {model_type}; it belongs under model.{home}")


# Internal model name -> the JuPedSim model it builds from the settings keys.
_MODEL_BUILDERS = {
    "CollisionFreeSpeedModel": lambda p: jps.CollisionFreeSpeedModelTordeux2016(
        strength_neighbor_repulsion=p.get("strength_neighbor_repulsion", 2.6),
        range_neighbor_repulsion=p.get("range_neighbor_repulsion", 0.1),
    ),
    # V2 and V3 take their repulsion params per agent (set in
    # create_agent_state), so the operational model itself takes no args.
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
