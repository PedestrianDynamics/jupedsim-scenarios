"""Every sampled agent carries the population profile it was drawn from."""

from __future__ import annotations

import numpy as np
import pytest

import jupedsim_scenarios as js
from jupedsim_scenarios.population import (
    GROUPS_KEY,
    _sample_agent_values_with_profiles,
    sample_flow_arrival,
    sample_flow_arrival_with_profile,
)

LEGACY = {
    "radius": 0.2,
    "radius_distribution": "gaussian",
    "radius_std": 0.03,
    "v0": 1.3,
    "v0_distribution": "gaussian",
    "v0_std": 0.2,
}


def _group(profile, share, v0, radius=0.2):
    return {
        "profile": profile,
        "share": share,
        "radius": radius,
        "radius_distribution": "constant",
        "radius_std": None,
        "v0": v0,
        "v0_distribution": "gaussian",
        "v0_std": 0.1,
    }


MIX = {GROUPS_KEY: [_group("slow", 70, 0.8), _group("fast", 30, 1.6, radius=0.25)]}
SINGLE = {GROUPS_KEY: [_group("only", 100, 1.2)]}


def test_legacy_area_has_no_profile():
    _, _, profiles = _sample_agent_values_with_profiles(LEGACY, 5, np.random.RandomState(0))
    assert profiles == [None] * 5


def test_single_group_labels_every_agent():
    _, _, profiles = _sample_agent_values_with_profiles(SINGLE, 5, np.random.RandomState(0))
    assert profiles == ["only"] * 5


def test_mix_profiles_match_sampled_values():
    radii, _, profiles = _sample_agent_values_with_profiles(MIX, 100, np.random.RandomState(2))
    assert profiles.count("slow") == 70 and profiles.count("fast") == 30
    for radius, profile in zip(radii, profiles, strict=True):
        assert radius == (0.2 if profile == "slow" else 0.25)


@pytest.mark.parametrize("params", [LEGACY, SINGLE, MIX], ids=["legacy", "single", "mix"])
def test_flow_profile_variant_keeps_values_and_rng_stream(params):
    rng_a, rng_b = np.random.RandomState(9), np.random.RandomState(9)
    for _ in range(20):
        r, v, _ = sample_flow_arrival_with_profile(params, rng_a)
        assert (r, v) == sample_flow_arrival(params, rng_b)
    assert rng_a.random_sample() == rng_b.random_sample()


def test_flow_arrival_profile_matches_drawn_group():
    rng = np.random.RandomState(1)
    arrivals = [sample_flow_arrival_with_profile(MIX, rng) for _ in range(200)]
    assert {p for _, _, p in arrivals} == {"slow", "fast"}
    for r, _, p in arrivals:
        assert r == (0.2 if p == "slow" else 0.25)
    assert sample_flow_arrival_with_profile(LEGACY, rng)[2] is None


def test_flow_profile_sampler_is_exported():
    assert js.sample_flow_arrival_with_profile is sample_flow_arrival_with_profile
