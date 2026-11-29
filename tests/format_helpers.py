"""Shared helpers for tests that read the scenario format v3 files."""

import json
from importlib import resources
from pathlib import Path

from jupedsim_scenarios import Scenario
from jupedsim_scenarios.engine_input import to_engine_input

FORMAT_DIR = Path(__file__).parent / "format"
VALID = sorted((FORMAT_DIR / "valid").glob("*.json"))


def load_schema() -> dict:
    path = resources.files("jupedsim_scenarios") / "schema" / "scenario-v3.json"
    return json.loads(path.read_text())


def read_valid(name: str) -> dict:
    return json.loads((FORMAT_DIR / "valid" / f"{name}.json").read_text())


def read_invalid(name: str) -> dict:
    return json.loads((FORMAT_DIR / "invalid" / f"{name}.json").read_text())


def scenario_from(data: dict) -> Scenario:
    engine, wkt = to_engine_input(data)
    settings = engine["config"]["simulation_settings"]
    params = dict(settings["simulationParams"])
    return Scenario(
        raw=engine,
        walkable_area_wkt=wkt,
        model_type=params["model_type"],
        seed=settings["baseSeed"],
        sim_params=params,
    )
