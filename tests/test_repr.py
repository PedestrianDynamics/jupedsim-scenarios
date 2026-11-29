"""``Scenario`` __repr__ and _repr_html_ contracts.

The default dataclass repr would dump the entire ``raw`` JSON dict —
useless in a Jupyter cell and noisy in stack traces. The custom repr
keeps it to one autocomplete-friendly line; ``_repr_html_`` powers the
nicer table view in notebooks.
"""

from __future__ import annotations

from format_helpers import bare_document

from jupedsim_scenarios import Scenario

SQUARE = [[0, 0], [1, 0], [1, 1], [0, 1]]


def _area(**extra) -> dict:
    return {"region": "floor", "boundary": SQUARE, **extra}


def _scenario() -> Scenario:
    data = bare_document(1, 1)
    data["exits"] = {"e0": {"areas": [_area()]}, "e1": {"areas": [_area()]}}
    data["start_areas"] = {
        "d0": _area(initial={"number": 20}),
        "d1": _area(arrivals=[{"start": 0, "end": 5, "number": 5}]),
    }
    data["waypoints"] = {"c0": {"areas": [_area()]}}
    data["zones"] = {f"z{i}": {"region": "floor", "speed_factor": 1.0} for i in range(3)}
    return Scenario(raw=data)


def test_repr_is_one_line_and_contains_key_facts():
    r = repr(_scenario())
    assert "\n" not in r
    assert "CollisionFreeSpeedModel" in r
    assert "seed=42" in r
    assert "agents≈25" in r
    assert "exits=2" in r
    assert "start_areas=2" in r
    assert "waypoints=1" in r
    assert "zones=3" in r


def test_repr_does_not_dump_raw_dict():
    # The original dataclass repr would inline ``raw`` — make sure ours
    # doesn't accidentally regress into that.
    r = repr(_scenario())
    assert "{" not in r
    assert "raw=" not in r


def test_repr_html_is_valid_table_markup():
    html = _scenario()._repr_html_()
    assert html.startswith("<table")
    assert html.endswith("</table>")
    assert html.count("<tr>") == html.count("</tr>")
    for field in ("Model", "Seed", "Exits", "Start areas", "Waypoints", "Zones"):
        assert f">{field}<" in html


def test_repr_html_reflects_field_values():
    html = _scenario()._repr_html_()
    assert "CollisionFreeSpeedModel" in html
    assert ">42<" in html
    assert ">~25<" in html
