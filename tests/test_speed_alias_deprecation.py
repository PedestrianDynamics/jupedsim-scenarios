"""Deprecation contract for the ``v0`` → ``desired_speed`` rename.

``v0``, ``v0_std`` and ``v0_distribution`` were the original keys on
``Scenario.set_agent_params``; ``desired_speed*`` are now canonical and
the old spellings warn. Both land in the start area's profile.
"""

from __future__ import annotations

import warnings

import pytest
from format_helpers import read_valid

from jupedsim_scenarios import Scenario


def _scenario() -> Scenario:
    return Scenario(raw=read_valid("waiting_corridor"))


def _speed(s: Scenario) -> dict:
    profile = s.start_areas["hall"]["profiles"][0]["profile"]
    return s.raw["agent_profiles"][profile]["desired_speed"]


def test_v0_kwarg_warns_and_maps_to_desired_speed():
    s = _scenario()
    with pytest.warns(DeprecationWarning, match="'v0' is deprecated"):
        s.set_agent_params("hall", v0=1.3)
    assert _speed(s)["mean"] == 1.3


def test_v0_std_and_v0_distribution_warn():
    s = _scenario()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        s.set_agent_params(
            "hall", v0=1.0, v0_std=0.1, v0_distribution="gaussian"
        )
    messages = [str(w.message) for w in caught if w.category is DeprecationWarning]
    assert any("'v0' is deprecated" in m for m in messages)
    assert any("'v0_std' is deprecated" in m for m in messages)
    assert any("'v0_distribution' is deprecated" in m for m in messages)


def test_desired_speed_kwarg_is_silent():
    s = _scenario()
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        s.set_agent_params("hall", desired_speed=1.1)
    assert _speed(s)["mean"] == 1.1


def test_conflicting_v0_and_desired_speed_raises():
    s = _scenario()
    with pytest.warns(DeprecationWarning), pytest.raises(TypeError, match="conflicting"):
        s.set_agent_params("hall", desired_speed=1.0, v0=1.5)


def test_matching_v0_and_desired_speed_is_allowed():
    s = _scenario()
    with pytest.warns(DeprecationWarning):
        s.set_agent_params("hall", desired_speed=1.2, v0=1.2)
    assert _speed(s)["mean"] == 1.2
