"""``Scenario.exits/start_areas/waypoints/zones/routes`` return read-only views.

Top-level mutation (adding or removing entries via the property) raises
``TypeError`` so callers can't bypass the setters' invariants. The
nested per-element dicts are still mutable — that's the surface the
setters write through.
"""

from __future__ import annotations

import pytest
from format_helpers import read_valid

from jupedsim_scenarios import Scenario


def _scenario() -> Scenario:
    data = read_valid("waiting_corridor")
    data["zones"] = {"z0": {"region": "floor", "speed_factor": 1.0}}
    return Scenario(raw=data)


@pytest.mark.parametrize(
    "attr,key",
    [
        ("exits", "e1"),
        ("start_areas", "d1"),
        ("waypoints", "c1"),
        ("zones", "z1"),
        ("routes", "r1"),
        ("regions", "upper"),
    ],
)
def test_view_rejects_top_level_mutation(attr, key):
    s = _scenario()
    with pytest.raises(TypeError):
        getattr(s, attr)[key] = {}


def test_nested_dicts_remain_mutable():
    s = _scenario()
    # Setters reach inside; that path must keep working.
    s.start_areas["hall"]["initial"]["number"] = 9
    assert s.raw["start_areas"]["hall"]["initial"]["number"] == 9


def test_setters_still_function():
    s = _scenario()
    s.set_initial_count("hall", 5)
    s.set_zone_speed_factor("z0", 2.0)
    s.set_waypoint_waiting_time("desk", 3.0)
    assert s.start_areas["hall"]["initial"] == {"number": 5}
    assert s.zones["z0"]["speed_factor"] == 2.0
    assert s.waypoints["desk"]["waiting_time"]["mean"] == 3.0
