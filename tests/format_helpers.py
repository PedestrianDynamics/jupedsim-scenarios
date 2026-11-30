"""Shared helpers for tests that read the scenario format v3 files."""

import json
from importlib import resources
from pathlib import Path

from jupedsim_scenarios import ScenarioResult, ScenarioRunner

FORMAT_DIR = Path(__file__).parent / "format"
VALID = sorted((FORMAT_DIR / "valid").glob("*.json"))


def load_schema() -> dict:
    path = resources.files("jupedsim_scenarios") / "schema" / "scenario-v3.json"
    return json.loads(path.read_text())


def read_valid(name: str) -> dict:
    return json.loads((FORMAT_DIR / "valid" / f"{name}.json").read_text())


def read_invalid(name: str) -> dict:
    return json.loads((FORMAT_DIR / "invalid" / f"{name}.json").read_text())


def engine_runner(engine: dict, walkable_wkt: str, **kwargs) -> ScenarioRunner:
    """A runner on an engine dictionary; the steering engine that ran one is removed.

    The tests that call it are skipped until they are ported or removed.
    """
    del engine, walkable_wkt, kwargs
    raise RuntimeError("the steering engine is removed; an engine dictionary cannot run")


def run_engine(engine: dict, walkable_wkt: str, **kwargs) -> ScenarioResult:
    """Run an engine dictionary to completion."""
    with engine_runner(engine, walkable_wkt, **kwargs) as runner:
        runner.run_until()
        return runner.result()


def bare_document(width: float = 10, height: float = 10, **simulation) -> dict:
    """A v3 document with one rectangular region and nothing else.

    It needs a start area before it validates; ``simulation`` overrides
    seed, dt or max_time.
    """
    return {
        "format_version": 3,
        "geometry": {
            "regions": [
                {
                    "id": "floor",
                    "height": 0.0,
                    "boundary": [[0, 0], [width, 0], [width, height], [0, height]],
                    "holes": [],
                }
            ]
        },
        "simulation": {"seed": 42, "dt": 0.01, "max_time": 60, **simulation},
        "model": {"type": "CollisionFreeSpeedModel"},
        "start_areas": {},
    }


def corridor_engine_input() -> tuple[dict, str]:
    """The corridor fixture as engine input, for engine-level tests.

    Its start area carries radius and speed directly (no population mix),
    as the old corridor file did.
    """
    from jupedsim_scenarios.engine_input import to_engine_input

    fixture = Path(__file__).parent / "fixtures" / "corridor_simple.json"
    data = json.loads(fixture.read_text())
    profiles = data.pop("agent_profiles")
    for area in data["start_areas"].values():
        (item,) = area.pop("profiles")
        profile = profiles[item["profile"]]
        data["model"]["agent_defaults"] = {
            field: profile[field]["mean"] for field in ("radius", "desired_speed")
        }
    return to_engine_input(data)
