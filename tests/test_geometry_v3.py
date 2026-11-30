"""The JuPedSim geometry built from a v3 document."""

import pytest
from format_helpers import read_valid
from shapely.geometry import Point

from jupedsim_scenarios.format_v3 import ScenarioFormatError, validate
from jupedsim_scenarios.geometry import (
    area_of,
    build_geometry,
    connector_heights,
    heights_at,
    region_heights,
)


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


def _heights(data):
    built = build_geometry(data)
    return built, region_heights(data, built.region_ids)


def _jps_id(built, name):
    return built.regions[name].id


def test_floor_heights_are_exact():
    built, heights = _heights(read_valid("staircase"))
    for name, height in (("ground", 0.0), ("upper", 3.0), ("landing", 1.5)):
        region = [_jps_id(built, name)] * 2
        assert heights_at([2.0, 13.5], [2.0, 7.0], region, heights).tolist() == [height, height]


def test_connector_edges_are_at_the_heights_of_the_regions_they_join():
    built, heights = _heights(read_valid("staircase"))
    lower = heights[_jps_id(built, "stair_lower")]
    upper = heights[_jps_id(built, "stair_upper")]
    assert connector_heights([8.0, 8.0], [6.5, 8.5], lower).tolist() == [0.0, 0.0]
    assert connector_heights([13.0, 13.0], [6.5, 8.5], lower).tolist() == [1.5, 1.5]
    assert connector_heights([13.0], [10.0], upper).tolist() == [1.5]
    assert connector_heights([8.0], [10.0], upper).tolist() == [3.0]


def test_connector_height_rises_monotonically_along_the_stair():
    built, heights = _heights(read_valid("staircase"))
    xs = [8.0 + 0.25 * i for i in range(21)]
    z = connector_heights(xs, [7.5] * len(xs), heights[_jps_id(built, "stair_lower")])
    assert all(b > a for a, b in zip(z[:-1], z[1:], strict=True))


def _sheared_staircase():
    """The staircase with the lower stair's ground edge moved by 2 m along it."""
    data = read_valid("staircase")
    data["geometry"]["regions"][0]["holes"] = [[[8, 4], [14, 4], [14, 12], [8, 12], [8, 7]]]
    data["geometry"]["connectors"][0]["from_edge"] = [[8, 4], [8, 7]]
    return data


@pytest.mark.parametrize("data", [read_valid("staircase"), _sheared_staircase()])
def test_connector_height_matches_jupedsim(data):
    built, heights = _heights(data)
    for name in ("stair_lower", "stair_upper"):
        polygon = built.polygon(name)
        points = [p for p in _grid(polygon.bounds) if polygon.contains(Point(p))]
        region = [_jps_id(built, name)] * len(points)
        z = heights_at([p[0] for p in points], [p[1] for p in points], region, heights)
        expected = [built.regions[name].at(x, y).z for x, y in points]
        assert z.tolist() == pytest.approx(expected, abs=1e-6)


def _grid(bounds, step=0.25):
    x0, y0, x1, y1 = bounds
    nx, ny = int((x1 - x0) / step) + 1, int((y1 - y0) / step) + 1
    return [(x0 + i * step, y0 + j * step) for i in range(nx) for j in range(ny)]
