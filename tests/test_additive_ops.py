"""``Scenario.add_*`` / ``remove_*`` operations.

Scientists who never used the web UI can extend a loaded scenario in
pure Python — adding start areas, exits, zones, and waypoints without
cracking open ``Scenario.raw``. The methods write format v3.
"""

from __future__ import annotations

import pytest
from format_helpers import bare_document
from shapely.geometry import Polygon

from jupedsim_scenarios import Scenario


def _scenario() -> Scenario:
    return Scenario(raw=bare_document())


# -- add_start_area ----------------------------------------------------


def test_add_start_area_assigns_id_and_records_polygon():
    s = _scenario()
    did = s.add_start_area([(0, 0), (2, 0), (2, 2), (0, 2)], number=20)
    assert did == "start_area_0"
    entry = s.start_areas[did]
    assert entry["initial"] == {"number": 20}
    # Outlines are stored without the closing point.
    assert entry["boundary"] == [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]


def test_add_start_area_accepts_shapely_polygon():
    s = _scenario()
    poly = Polygon([(0, 0), (2, 0), (2, 2), (0, 2)])
    did = s.add_start_area(poly, number=5, desired_speed=1.4)
    profile = s.raw["agent_profiles"][s.start_areas[did]["profiles"][0]["profile"]]
    assert profile["desired_speed"] == {"distribution": "constant", "mean": 1.4}


def test_add_start_area_auto_id_picks_next_free_index():
    s = _scenario()
    s.add_start_area([(0, 0), (1, 0), (1, 1)])
    s.add_start_area([(2, 2), (3, 2), (3, 3)])
    s.remove_start_area("start_area_0")
    # Max existing is _1; next free is _2 (we don't recycle freed ids).
    next_id = s.add_start_area([(4, 4), (5, 4), (5, 5)])
    assert next_id == "start_area_2"


def test_add_start_area_explicit_id_collision_raises():
    s = _scenario()
    s.add_start_area([(0, 0), (1, 0), (1, 1)], key="my-source")
    with pytest.raises(ValueError, match="already exists"):
        s.add_start_area([(2, 2), (3, 2), (3, 3)], key="my-source")


def test_add_start_area_unknown_kwarg_raises():
    s = _scenario()
    with pytest.raises(TypeError, match="received unknown keyword"):
        s.add_start_area([(0, 0), (1, 0), (1, 1)], radius_dist="gaussian")
    assert not s.start_areas


def test_add_start_area_too_few_points_raises():
    s = _scenario()
    with pytest.raises(ValueError, match="at least 3"):
        s.add_start_area([(0, 0), (1, 0)])


# -- add_exit ---------------------------------------------------------


def test_add_exit_records_throughput_limit():
    s = _scenario()
    eid = s.add_exit([(8, 0), (10, 0), (10, 10), (8, 10)], max_throughput=1.5)
    assert s.exits[eid]["max_throughput"] == 1.5
    assert s.exits[eid]["areas"] == [
        {"region": "floor", "boundary": [[8.0, 0.0], [10.0, 0.0], [10.0, 10.0], [8.0, 10.0]]}
    ]


def test_add_exit_default_no_limit():
    s = _scenario()
    eid = s.add_exit([(8, 0), (10, 0), (10, 10), (8, 10)])
    assert "max_throughput" not in s.exits[eid]


# -- add_zone + add_waypoint ---------------------------------------------


def test_add_zone_records_speed_factor():
    s = _scenario()
    zid = s.add_zone([(2, 2), (4, 2), (4, 4), (2, 4)], speed_factor=0.5)
    assert s.zones[zid]["speed_factor"] == 0.5
    assert s.zones[zid]["region"] == "floor"


def test_add_waypoint_records_waiting_time():
    s = _scenario()
    sid = s.add_waypoint([(5, 5), (6, 5), (6, 6), (5, 6)], waiting_time=3.0)
    assert s.waypoints[sid]["waiting_time"] == {"distribution": "constant", "mean": 3.0}
    assert sid in s.raw["waypoints"]


def test_add_waypoint_without_wait_has_no_waiting_time():
    s = _scenario()
    sid = s.add_waypoint([(5, 5), (6, 5), (6, 6), (5, 6)])
    assert "waiting_time" not in s.waypoints[sid]


# -- remove_* ---------------------------------------------------------


def test_remove_start_area_pops_entry():
    s = _scenario()
    did = s.add_start_area([(0, 0), (1, 0), (1, 1)])
    s.remove_start_area(did)
    assert did not in s.start_areas


def test_remove_unknown_raises():
    s = _scenario()
    with pytest.raises(KeyError):
        s.remove_start_area("nope")
    with pytest.raises(KeyError):
        s.remove_exit("nope")
    with pytest.raises(KeyError):
        s.remove_zone("nope")
    with pytest.raises(KeyError):
        s.remove_waypoint("nope")


def test_remove_exit_accepts_int_index():
    s = _scenario()
    s.add_exit([(8, 0), (10, 0), (10, 10), (8, 10)])  # index 0
    s.add_exit([(0, 8), (2, 8), (2, 10), (0, 10)])    # index 1
    assert len(s.exits) == 2
    s.remove_exit(0)
    assert len(s.exits) == 1
    # Negative / out-of-range index raises IndexError with the same
    # shape as start areas/zones/waypoints.
    with pytest.raises(IndexError):
        s.remove_exit(5)
