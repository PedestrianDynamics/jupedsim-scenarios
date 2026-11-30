"""Shared helpers for tests that read the scenario format v3 files."""

import json
from importlib import resources
from pathlib import Path

FORMAT_DIR = Path(__file__).parent / "format"
VALID = sorted((FORMAT_DIR / "valid").glob("*.json"))


def load_schema() -> dict:
    path = resources.files("jupedsim_scenarios") / "schema" / "scenario-v3.json"
    return json.loads(path.read_text())


def read_valid(name: str) -> dict:
    return json.loads((FORMAT_DIR / "valid" / f"{name}.json").read_text())


def read_invalid(name: str) -> dict:
    return json.loads((FORMAT_DIR / "invalid" / f"{name}.json").read_text())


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
