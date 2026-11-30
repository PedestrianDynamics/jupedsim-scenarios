"""``validate_agent_parameters`` checks the per-agent model fields of a v3 document.

The bounds below are copied from the spec's "Per-field bounds" table
(JuPedSim ``CheckModelConstraint`` plus library bounds) rather than read
from ``FIELD_BOUNDS``, so a wrong entry in the library table fails here.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from format_helpers import read_invalid, read_valid

from jupedsim_scenarios import (
    Scenario,
    ScenarioFormatError,
    ScenarioRunner,
    validate_agent_parameters,
)

TORDEUX = "CollisionFreeSpeedModelTordeux2016"
CSM = "CollisionFreeSpeedModel"
MOTIVATION = "MotivationCollisionFreeSpeedModel"
AVM = "AnticipationVelocityModel"
GCFM = "GeneralizedCentrifugalForceModel"
SFM = "SocialForceModel"
INF = math.inf

# (model, field, lo, lo_open, hi, hi_open); None = unbounded on that side.
SPEC_BOUNDS = [
    (TORDEUX, "time_gap", 0.1, False, 10, False),
    (CSM, "time_gap", 0.1, False, 10, False),
    (CSM, "strength_neighbor_repulsion", 0, False, None, False),
    (CSM, "strength_geometry_repulsion", 0, False, None, False),
    (CSM, "range_neighbor_repulsion", 0, True, None, False),
    (CSM, "range_geometry_repulsion", 0, True, None, False),
    (MOTIVATION, "time_gap", 0.1, False, 10, False),
    (MOTIVATION, "strength_neighbor_repulsion", 0, False, None, False),
    (MOTIVATION, "strength_geometry_repulsion", 0, False, None, False),
    (MOTIVATION, "range_neighbor_repulsion", 0.01, False, None, False),
    (MOTIVATION, "range_geometry_repulsion", 0.01, False, None, False),
    (MOTIVATION, "range_x_scale", 0.01, False, None, False),
    (MOTIVATION, "range_y_scale", 0.01, False, None, False),
    (MOTIVATION, "theta_max_upper_bound", 0, False, math.pi, False),
    (MOTIVATION, "agent_buffer", 0, False, 100, False),
    (AVM, "time_gap", 0, True, 10, False),
    (AVM, "strength_neighbor_repulsion", 0, False, 20, False),
    (AVM, "range_neighbor_repulsion", 0, True, 5, False),
    (AVM, "wall_buffer_distance", 0, False, 1, False),
    (AVM, "anticipation_time", 0, False, 5, False),
    (AVM, "reaction_time", 0, True, 1, False),
    (GCFM, "mass", 1, False, 100, False),
    (GCFM, "tau", 0.1, False, 10, False),
    (GCFM, "a_v", 0, False, 10, False),
    (GCFM, "a_min", 0.1, False, 1, False),
    (GCFM, "b_min", 0.1, False, 1, False),
    # b_max's lower edge is the effective b_min, tested on its own below.
    (GCFM, "b_max", None, False, 2, False),
    (SFM, "mass", 0, True, None, False),
    (SFM, "reaction_time", 0, True, None, False),
    (SFM, "agent_scale", 0, False, None, False),
    (SFM, "obstacle_scale", 0, False, None, False),
    (SFM, "force_distance", 0, True, None, False),
]


def _edge_cases():
    for model, field, lo, lo_open, hi, hi_open in SPEC_BOUNDS:
        if lo is not None:
            inside = math.nextafter(lo, INF) if lo_open else lo
            outside = lo if lo_open else math.nextafter(lo, -INF)
            yield pytest.param(model, field, inside, outside, id=f"{model}-{field}-lo")
        if hi is not None:
            inside = math.nextafter(hi, -INF) if hi_open else hi
            outside = hi if hi_open else math.nextafter(hi, INF)
            yield pytest.param(model, field, inside, outside, id=f"{model}-{field}-hi")


def _document(model: str, defaults: dict | None = None, profile: dict | None = None) -> dict:
    """The waiting corridor with ``model``, its agent defaults and one profile."""
    data = read_valid("waiting_corridor")
    data["model"] = {"type": model, "agent_defaults": {"radius": 0.2, **(defaults or {})}}
    if profile is not None:
        fields = {name: {"distribution": "constant", "mean": v} for name, v in profile.items()}
        data["agent_profiles"] = {"p": fields}
        data["start_areas"]["hall"]["profiles"] = [{"profile": "p", "share": 1}]
    return data


def _rejected(data: dict) -> ScenarioFormatError:
    with pytest.raises(ScenarioFormatError) as excinfo:
        validate_agent_parameters(data)
    return excinfo.value


def _fields(model: str, field: str, value: float) -> dict:
    """``field`` at ``value``; b_min's upper edge would trip b_max >= b_min."""
    fields = {field: value}
    if model == GCFM and field == "b_min":
        fields["b_max"] = 2
    return fields


@pytest.mark.parametrize(("model", "field", "inside", "outside"), _edge_cases())
def test_bounds_edges_of_agent_defaults(model, field, inside, outside):
    validate_agent_parameters(_document(model, _fields(model, field, inside)))
    error = _rejected(_document(model, _fields(model, field, outside)))
    assert error.path == f"model.agent_defaults.{field}"
    assert "is outside" in str(error) and f"{field} of {model}" in str(error)


@pytest.mark.parametrize(("model", "field", "inside", "outside"), _edge_cases())
def test_bounds_edges_of_a_profile_mean(model, field, inside, outside):
    validate_agent_parameters(_document(model, profile=_fields(model, field, inside)))
    error = _rejected(_document(model, profile=_fields(model, field, outside)))
    assert error.path == f"agent_profiles.p.{field}"
    assert f"{field} of {model}" in str(error)


def test_time_gap_far_outside_is_rejected():
    error = _rejected(_document(CSM, {"time_gap": 99}))
    assert (
        str(error)
        == "model.agent_defaults.time_gap: value 99 is outside [0.1, 10] for time_gap of CollisionFreeSpeedModel"
    )


@pytest.mark.parametrize("value", [True, np.bool_(True), math.nan, math.inf, -math.inf])
def test_rejects_bool_nan_inf(value):
    error = _rejected(_document(CSM, {"strength_neighbor_repulsion": value}))
    assert str(error) == "model.agent_defaults.strength_neighbor_repulsion: must be a number"


def test_numpy_float_is_accepted():
    validate_agent_parameters(_document(CSM, {"time_gap": np.float64(2.0)}))


def test_unknown_field_is_named():
    error = _rejected(_document(CSM, profile={"strenght_neighbor_repulsion": 1}))
    assert str(error) == (
        "agent_profiles.p.strenght_neighbor_repulsion: is not a per-agent field of "
        "CollisionFreeSpeedModel"
    )
    error = _rejected(_document(GCFM, {"b_maxx": 1.0}))
    assert (
        str(error)
        == "model.agent_defaults.b_maxx: not a parameter of GeneralizedCentrifugalForceModel"
    )


def test_model_level_field_is_rejected_per_agent():
    error = _rejected(_document(TORDEUX, profile={"strength_neighbor_repulsion": 2.0}))
    assert error.path == "agent_profiles.p.strength_neighbor_repulsion"
    assert "model-level parameter" in str(error)
    error = _rejected(_document(TORDEUX, {"strength_neighbor_repulsion": 2.0}))
    assert error.path == "model.agent_defaults.strength_neighbor_repulsion"
    assert "belongs under model.parameters" in str(error)


@pytest.mark.parametrize("field", ["radius", "desired_speed"])
def test_radius_and_speed_must_be_above_zero(field):
    error = _rejected(_document(CSM, {field: 0.0}))
    assert str(error) == f"model.agent_defaults.{field}: must be positive"
    error = _rejected(_document(CSM, profile={field: 0.0}))
    assert str(error) == f"agent_profiles.p.{field}.mean: must be positive"


def test_document_without_per_agent_fields_is_valid():
    validate_agent_parameters(read_valid("waiting_corridor"))


def test_old_format_gets_the_loading_error():
    error = _rejected(read_invalid("old_format"))
    assert error.path == "format_version"
    assert "old scenario format" in str(error)


def test_gcfm_b_max_below_the_default_b_min():
    error = _rejected(_document(GCFM, {"b_min": 0.4, "b_max": 0.3}))
    assert str(error) == (
        "model.agent_defaults.b_max: b_max 0.3 is below b_min 0.4 of "
        "GeneralizedCentrifugalForceModel"
    )


def test_gcfm_b_min_above_the_fallback_b_max():
    error = _rejected(_document(GCFM, {"b_min": 0.5}))
    assert error.path == "model.agent_defaults.b_min"
    assert "b_max 0.4 is below b_min 0.5" in str(error)


def test_gcfm_profile_b_max_below_the_inherited_b_min():
    error = _rejected(_document(GCFM, {"b_min": 0.4, "b_max": 0.8}, profile={"b_max": 0.3}))
    assert error.path == "agent_profiles.p.b_max"
    assert "b_max 0.3 is below b_min 0.4" in str(error)


def test_gcfm_profile_b_min_above_the_inherited_b_max():
    error = _rejected(_document(GCFM, profile={"b_min": 0.5}))
    assert error.path == "agent_profiles.p.b_min"
    assert "b_max 0.4 is below b_min 0.5" in str(error)


def test_gcfm_equal_b_min_and_b_max_are_accepted():
    validate_agent_parameters(_document(GCFM, {"b_min": 0.4, "b_max": 0.4}))
    validate_agent_parameters(_document(GCFM, profile={"b_min": 0.6, "b_max": 0.6}))


def test_gcfm_b_pair_is_rejected_at_set_up():
    data = _document(GCFM, {"b_min": 0.4, "b_max": 0.3})
    with pytest.raises(ScenarioFormatError) as excinfo:
        ScenarioRunner(Scenario(raw=data), seed=1)
    assert excinfo.value.path == "model.agent_defaults.b_max"
