"""Script API for model parameters and the precedence warning.

A start area's profile that sets a per-agent model field overrides
``model.agent_defaults`` for that area; changing the default warns once,
naming those areas. Per-area overrides themselves run only on the engine
input until plan B (``to_engine_input`` rejects per-profile model fields).
"""

from __future__ import annotations

import copy
import logging
import pathlib
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("jupedsim")

import jupedsim as jps
from format_helpers import read_valid, run_engine

from jupedsim_scenarios import (
    AgentParameterError,
    Scenario,
    load_scenario,
    run_sweep,
    run_sweep_from_factory,
)
from jupedsim_scenarios.agent_parameters import validate_agent_parameters
from jupedsim_scenarios.engine_input import to_engine_input

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
V2 = "CollisionFreeSpeedModelV2"
KEY = "agent_parameter_overrides"
WARNING_TEXT = (
    "model.agent_defaults.time_gap changes the default of time_gap; spawn areas "
    "that override it keep their value: fast"
)


def _two_area_scenario():
    """Area "fast" has a profile that sets time_gap; area "slow" inherits it."""
    data = read_valid("waiting_corridor")
    data["model"]["agent_defaults"] = {"radius": 0.2, "desired_speed": 1.2}
    data["agent_profiles"] = {
        "quick": {"time_gap": {"distribution": "constant", "mean": 0.5}},
        "plain": {"radius": {"distribution": "constant", "mean": 0.2}},
    }
    fast = data["start_areas"].pop("hall")
    fast["profiles"] = [{"profile": "quick", "share": 1}]
    slow = copy.deepcopy(fast)
    slow["profiles"] = [{"profile": "plain", "share": 1}]
    data["start_areas"] = {"fast": fast, "slow": slow}
    return Scenario(raw=data)


def _precedence_records(caplog):
    return [
        r
        for r in caplog.records
        if r.name == "jupedsim_scenarios" and r.levelno == logging.WARNING
        and "changes the default of" in r.getMessage()
    ]


def test_numpy_integers_validate_and_numpy_bool_is_rejected():
    data = {
        "distributions": {
            "jps-distributions_0": {
                "parameters": {KEY: {V2: {"time_gap": np.int64(2)}}},
            }
        }
    }
    settings = SimpleNamespace(time_gap=np.int64(3), strength_neighbor_repulsion=2.6,
                               range_neighbor_repulsion=0.1)
    validate_agent_parameters(data, V2, settings)
    data["distributions"]["jps-distributions_0"]["parameters"][KEY] = {}
    validate_agent_parameters(data, V2, settings)
    data["distributions"]["jps-distributions_0"]["parameters"][KEY] = {
        V2: {"time_gap": np.bool_(True)}
    }
    with pytest.raises(AgentParameterError, match='"time_gap"'):
        validate_agent_parameters(data, V2, settings)


@pytest.mark.skip(reason="steering engine, removed with it")
def test_invalid_override_fails_before_placement(monkeypatch):
    scenario = load_scenario(str(FIXTURES / "corridor_simple.json"))
    engine, wkt = to_engine_input(scenario.raw)
    engine["config"]["simulation_settings"]["simulationParams"]["model_type"] = V2
    for dist in engine["distributions"].values():
        dist["parameters"][KEY] = {V2: {"time_gap": 50.0}}
    calls = []
    original = jps.Simulation.add_agent

    def spy(self, *args, **kwargs):
        calls.append(args)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(jps.Simulation, "add_agent", spy)
    with pytest.raises(AgentParameterError, match='"time_gap"'):
        run_engine(engine, wkt)
    assert calls == []


def test_overriding_areas_names_profiles_that_set_the_field():
    scenario = _two_area_scenario()
    assert scenario.overriding_areas("time_gap") == ["fast"]
    assert scenario.overriding_areas("strength_neighbor_repulsion") == []


def test_set_model_params_warns_once_naming_overriders(caplog):
    scenario = _two_area_scenario()
    with caplog.at_level(logging.WARNING, logger="jupedsim_scenarios"):
        scenario.set_model_params(time_gap=2.0)
    records = _precedence_records(caplog)
    assert [r.getMessage() for r in records] == [WARNING_TEXT]


def test_set_model_params_no_warning_without_overriders(caplog):
    scenario = _two_area_scenario()
    with caplog.at_level(logging.WARNING, logger="jupedsim_scenarios"):
        scenario.set_model_params(range_neighbor_repulsion=0.2)
    assert _precedence_records(caplog) == []


def test_set_model_params_accepts_geometry_keys():
    scenario = _two_area_scenario()
    scenario.set_model_params(strength_geometry_repulsion=4.0, range_geometry_repulsion=0.03)
    assert scenario.raw["model"]["agent_defaults"]["strength_geometry_repulsion"] == 4.0
    assert scenario.sim_params["range_geometry_repulsion"] == 0.03


def test_set_model_params_stores_numpy_numbers_as_python_numbers():
    scenario = _two_area_scenario()
    scenario.set_model_params(time_gap=np.int64(2))
    stored = scenario.raw["model"]["agent_defaults"]["time_gap"]
    assert stored == 2 and type(stored) is int


def test_sweep_warning_once_per_run(caplog):
    base = _two_area_scenario()
    with caplog.at_level(logging.WARNING, logger="jupedsim_scenarios"):
        run_sweep(
            base,
            axes={"time_gap": [1.0, 2.0]},
            apply={"time_gap": lambda s, v: s.set_model_params(time_gap=v)},
            seeds=[1, 2],
        )
    assert [r.getMessage() for r in _precedence_records(caplog)] == [WARNING_TEXT]


def test_factory_sweep_warning_once_per_run(caplog):
    base = _two_area_scenario()

    def factory(params):
        s = base.copy()
        s.raw["model"]["agent_defaults"]["time_gap"] = params["time_gap"]
        return s

    with caplog.at_level(logging.WARNING, logger="jupedsim_scenarios"):
        run_sweep_from_factory(
            factory, trials=[{"time_gap": 1.0}, {"time_gap": 2.0}], seeds=[1, 2]
        )
    assert [r.getMessage() for r in _precedence_records(caplog)] == [WARNING_TEXT]
