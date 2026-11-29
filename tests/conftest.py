"""Shared fixtures for the test suite."""

from __future__ import annotations

import pathlib

import pytest

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture
def corridor_scenario():
    """A `Scenario` loaded from the corridor_simple.json fixture.

    Imported lazily so the suite still collects when jupedsim isn't
    installed — individual tests that need the simulation gate with
    `pytest.importorskip("jupedsim")`.
    """
    pytest.importorskip("jupedsim")
    from jupedsim_scenarios import load_scenario

    return load_scenario(FIXTURES / "corridor_simple.json")


@pytest.fixture
def corridor_v3():
    """The waiting corridor acceptance file: start area hall, waypoint desk, exit main."""
    from format_helpers import read_valid

    from jupedsim_scenarios import Scenario

    return Scenario(raw=read_valid("waiting_corridor"))


@pytest.fixture
def two_windows_scenario():
    """The two-windows acceptance file: start area source with two arrival windows."""
    from format_helpers import read_valid

    from jupedsim_scenarios import Scenario

    return Scenario(raw=read_valid("two_windows"))
