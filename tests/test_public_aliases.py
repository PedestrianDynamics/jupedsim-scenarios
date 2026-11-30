"""The population names exported by the package."""

from __future__ import annotations

import pytest


def test_population_names_are_exported():
    pytest.importorskip("jupedsim")
    import jupedsim_scenarios as js
    import jupedsim_scenarios.population as population

    assert js.PopulationMixError is population.PopulationMixError
    assert js.load_population_presets is population.load_population_presets
    assert js.allocate_counts is population.allocate_counts
    assert js.sample_flow_arrival is population.sample_flow_arrival
    assert js.sample_flow_arrival_with_profile is population.sample_flow_arrival_with_profile
