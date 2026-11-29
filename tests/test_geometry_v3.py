"""The JuPedSim geometry built from a v3 document."""

import pytest
from format_helpers import read_valid

from jupedsim_scenarios.format_v3 import ScenarioFormatError, validate
from jupedsim_scenarios.geometry import area_of, build_geometry


def test_staircase_builds_five_regions_with_their_heights():
    data = read_valid("staircase")
    built = build_geometry(data)
    assert sorted(built.regions) == ["ground", "landing", "stair_lower", "stair_upper", "upper"]
    assert len(built.geometry.regions()) == 5
    assert built.region_ids == {r.id: name for name, r in built.regions.items()}
    assert built.regions["upper"].at(2, 2).z == pytest.approx(3.0)
    assert built.regions["ground"].at(2, 2).z == pytest.approx(0.0)
    assert built.regions["landing"].at(13.5, 7).z == pytest.approx(1.5)


def test_connector_polygon_is_its_projection():
    built = build_geometry(read_valid("staircase"))
    assert built.polygon("stair_lower").area == pytest.approx(15.0)
    assert built.polygon("ground").area == pytest.approx(400.0 - 36.0)


def test_edge_that_is_not_an_edge_of_its_region_is_rejected():
    data = read_valid("staircase")
    data["geometry"]["connectors"][0]["from_edge"] = [[8, 6], [8, 8]]
    with pytest.raises(ScenarioFormatError) as info:
        build_geometry(data)
    assert info.value.path == "geometry.connectors.stair_lower"
    assert "is not an edge of region" in str(info.value)


def test_waiting_corridor_builds_one_region_with_its_hole():
    data = read_valid("waiting_corridor")
    built = build_geometry(data)
    assert list(built.regions) == ["floor"]
    assert len(built.polygon("floor").interiors) == len(data["geometry"]["regions"][0]["holes"])


def test_density_one_on_a_whole_stair_counts_its_projected_area():
    data = read_valid("staircase")
    boundary = [[8, 6], [13, 6], [13, 9], [8, 9]]
    area = area_of(data, "stair_lower", boundary)
    assert area == pytest.approx(15.0)
    assert round(1.0 * area) == 15


def test_area_of_excludes_holes():
    data = read_valid("staircase")
    assert area_of(data, "ground", [[6, 4], [16, 4], [16, 14], [6, 14]]) == pytest.approx(100 - 36)


def test_area_on_a_connector_is_checked_by_overlap():
    data = read_valid("staircase")
    data["zones"] = {"slow": {"region": "stair_lower", "boundary": [[9, 6], [11, 6], [11, 9]]}}
    data["zones"]["slow"]["speed_factor"] = 0.5
    validate(data)
    data["zones"]["slow"]["boundary"] = [[1, 1], [2, 1], [2, 2]]
    with pytest.raises(ScenarioFormatError, match="lies outside region 'stair_lower'"):
        validate(data)
