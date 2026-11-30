import json

import jsonschema
import pytest
from format_helpers import VALID, load_schema, read_invalid

SCHEMA_INVALID = [
    "wrong_version",
    "unknown_key",
    "missing_dt",
    "no_start_area",
    "start_area_empty",
    "wait_and_throughput",
    "window_zero",
    "old_format",
    "profile_with_bounds",
    "profile_without_mean",
    "gaussian_without_std",
    "unknown_distribution",
    "seed_too_large",
    "premovement_not_positive",
    "profile_radius_zero",
    "default_speed_zero",
    "profiles_empty",
]


def _validator() -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(load_schema())


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.stem)
def test_valid_files_match_the_schema(path):
    _validator().validate(json.loads(path.read_text()))


@pytest.mark.parametrize("name", SCHEMA_INVALID)
def test_schema_rejects(name):
    with pytest.raises(jsonschema.ValidationError):
        _validator().validate(read_invalid(name))


def test_schema_id():
    assert load_schema()["$id"] == "https://scenarios.jupedsim.org/schemas/scenario/v3.json"
