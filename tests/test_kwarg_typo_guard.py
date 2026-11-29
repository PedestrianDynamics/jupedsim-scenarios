"""Unknown kwargs on `set_agent_params` / `set_model_params` raise loudly.

A typo (`radius_dist=` for `radius_distribution=`,
`stength_neighbor_repulsion=` for `strength_...`) would otherwise write
a dead key and run the simulation with default parameters. The setter
catches it at the call site with a difflib suggestion.
"""

from __future__ import annotations

import pytest
from format_helpers import read_valid

from jupedsim_scenarios import Scenario


def _scenario() -> Scenario:
    return Scenario(raw=read_valid("waiting_corridor"))


def _profile(s: Scenario, area_id: str = "hall") -> dict:
    return s.raw["agent_profiles"][s.start_areas[area_id]["profiles"][0]["profile"]]


def test_set_agent_params_typo_raises_with_suggestion():
    s = _scenario()
    with pytest.raises(TypeError, match="radius_distribution"):
        s.set_agent_params("hall", radius_dist="gaussian")


def test_set_agent_params_unknown_with_no_close_match_raises():
    s = _scenario()
    with pytest.raises(TypeError, match="totally_made_up_key"):
        s.set_agent_params("hall", totally_made_up_key=1)


def test_set_agent_params_rejects_the_count():
    # The count is set_initial_count's job; set_agent_params holds the profile.
    s = _scenario()
    with pytest.raises(TypeError, match="number"):
        s.set_agent_params("hall", number=10)


def test_set_agent_params_accepts_known_kwargs():
    s = _scenario()
    s.set_agent_params("hall", radius=0.3, desired_speed=1.4)
    profile = _profile(s)
    assert profile["radius"]["mean"] == 0.3
    assert profile["desired_speed"]["mean"] == 1.4


def test_set_agent_params_deprecated_aliases_still_pass_guard():
    # v0* keys are deprecated (DeprecationWarning) but must still be in
    # the allow-list during the deprecation window.
    s = _scenario()
    with pytest.warns(DeprecationWarning):
        s.set_agent_params("hall", v0=1.3)
    assert _profile(s)["desired_speed"]["mean"] == 1.3


def test_set_model_params_typo_raises_with_suggestion():
    s = _scenario()
    s.model_type = "CollisionFreeSpeedModelTordeux2016"
    with pytest.raises(TypeError, match="strength_neighbor_repulsion"):
        s.set_model_params(stength_neighbor_repulsion=2.6)


def test_set_model_params_accepts_the_current_models_names():
    s = _scenario()
    s.model_type = "GeneralizedCentrifugalForceModel"
    s.set_model_params(max_neighbor_repulsion_force=9.0)
    s.model_type = "SocialForceModel"
    s.set_model_params(body_force=120000)
    s.model_type = "WarpDriverModel"
    s.set_model_params(sigma=0.5)
    assert s.raw["model"]["parameters"] == {"sigma": 0.5}


def test_build_model_forwards_warpdriver_params(monkeypatch):
    # wd_* keys must reach the jps.WarpDriverModel constructor instead of
    # being dropped by a builder that ignores sim_params.
    import jupedsim as jps

    from jupedsim_scenarios.runner import _build_model

    received = {}
    monkeypatch.setattr(jps, "WarpDriverModel", lambda **kwargs: received.update(kwargs))

    _build_model("WarpDriverModel", {"wd_sigma": 0.5, "wd_time_horizon": 3.0})
    assert received["sigma"] == 0.5
    assert received["time_horizon"] == 3.0


def test_set_model_params_unknown_raises():
    s = _scenario()
    with pytest.raises(TypeError, match="received unknown keyword arguments"):
        s.set_model_params(definitely_not_a_param=0.1)


def test_set_initial_count_validates_and_replaces_a_density():
    s = _scenario()
    s.start_areas["hall"]["initial"] = {"density": 1.0}
    s.set_initial_count("hall", 7)
    assert s.start_areas["hall"]["initial"] == {"number": 7}

    with pytest.raises(ValueError, match="positive integer"):
        s.set_initial_count("hall", 0)
