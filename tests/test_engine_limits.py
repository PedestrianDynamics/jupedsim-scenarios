"""Closed routes, scenarios without exits and several regions on the native engine."""

import json
import re

import pytest
from format_helpers import VALID, bare_document, read_valid
from shapely.geometry import Point, Polygon

from jupedsim_scenarios import (
    Scenario,
    ScenarioFormatError,
    ScenarioRunner,
    run_scenario,
    validate,
)
from jupedsim_scenarios.agents import StartArea
from jupedsim_scenarios.engine import Engine
from jupedsim_scenarios.geometry import area_of, build_geometry

WAIT = 2.0


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _run(data, **kwargs):
    kwargs.setdefault("every_nth_frame", 1)
    result = run_scenario(Scenario(data), engine="native", **kwargs)
    return result, result.trajectory_dataframe()


A, B = _rect(2, 0, 4, 10), _rect(26, 0, 28, 10)


def _shuttle(max_time=90):
    """Agents go round a closed route between ``a`` (with a wait) and ``b``."""
    data = bare_document(30, 10, max_time=max_time)
    data["waypoints"] = {
        "a": {
            "areas": [{"region": "floor", "boundary": A}],
            "waiting_time": {"distribution": "constant", "mean": WAIT},
        },
        "b": {"areas": [{"region": "floor", "boundary": B}]},
    }
    data["routes"] = {"shuttle": {"targets": ["a", "b"]}}
    data["start_areas"] = {
        "hall": {
            "region": "floor",
            "boundary": _rect(12, 2.3, 17, 6.9),
            "initial": {"number": 4},
            "routes": [{"route": "shuttle", "weight": 1.0}],
        }
    }
    return data


def _visits(rows, shapes):
    """Per agent, the areas it is in, in time order, with how long it stays (s)."""
    visits: list[list] = []
    for row in rows.itertuples():
        inside = next((name for name, s in shapes.items() if s.contains(Point(row.x, row.y))), None)
        if visits and visits[-1][0] == inside:
            visits[-1][2] = row.frame
            continue
        visits.append([inside, row.frame, row.frame])
    return [(name, (last - first) * 0.01) for name, first, last in visits if name is not None]


def test_closed_route_goes_round_until_max_time():
    result, table = _run(_shuttle())

    assert result.metrics["status"] == "completed" and result.success
    assert result.evacuation_time == pytest.approx(90.0)
    assert result.metrics["agents_remaining"] == 4 and result.agents_evacuated == 0
    shapes = {"a": Polygon(A), "b": Polygon(B)}
    for _, rows in table.sort_values("frame").groupby("id"):
        visits = _visits(rows, shapes)
        names = [name for name, _ in visits]
        assert names[:4] == ["a", "b", "a", "b"]
        assert all(first != second for first, second in zip(names, names[1:], strict=False))
        # The wait applies on every completed visit of ``a``.
        waits = [stay for name, stay in visits[:-1] if name == "a"]
        assert len(waits) >= 2 and min(waits) >= WAIT - 0.05


def test_an_agent_on_a_route_to_an_exit_left_at_max_time_is_a_timeout():
    data = _shuttle(max_time=5)
    data["exits"] = {"far": {"areas": [{"region": "floor", "boundary": _rect(29, 4, 30, 6)}]}}
    data["routes"]["out"] = {"targets": ["a", "far"]}
    data["start_areas"]["hall"]["routes"].append({"route": "out", "weight": 1.0})

    result = run_scenario(Scenario(data), engine="native")

    assert result.metrics["status"] == "timeout" and not result.success


def test_arrivals_not_created_on_a_closed_route_are_a_timeout():
    data = _shuttle(max_time=5)
    data["start_areas"]["hall"]["arrivals"] = [{"start": 0, "end": 100, "number": 40}]

    result = run_scenario(Scenario(data), engine="native")

    assert result.metrics["arrivals_not_created"] > 0
    assert result.metrics["status"] == "timeout" and not result.success


def test_a_scenario_without_exits_runs_on_closed_routes():
    data = _shuttle(max_time=20)
    assert "exits" not in data

    result = run_scenario(Scenario(data), engine="native")

    assert result.metrics["status"] == "completed" and result.success
    assert result.metrics["agents_remaining"] == 4


def test_a_start_area_without_a_route_needs_an_exit():
    data = _shuttle()
    data["start_areas"]["lobby"] = {
        "region": "floor",
        "boundary": _rect(18, 2, 22, 7),
        "initial": {"number": 2},
    }
    with pytest.raises(ScenarioFormatError) as excinfo:
        validate(data)
    assert excinfo.value.path == "start_areas.lobby"


def test_a_target_with_two_separate_areas_on_one_floor_takes_agents_at_both():
    data = bare_document(30, 10, max_time=60)
    west, east = _rect(0, 4, 1, 6), _rect(29, 4, 30, 6)
    data["exits"] = {
        "doors": {
            "areas": [
                {"region": "floor", "boundary": west},
                {"region": "floor", "boundary": east},
            ]
        }
    }
    data["start_areas"] = {
        "left": {"region": "floor", "boundary": _rect(3, 2.3, 7, 6.9), "initial": {"number": 3}},
        "right": {"region": "floor", "boundary": _rect(23, 2.3, 27, 6.9), "initial": {"number": 3}},
    }

    result, table = _run(data)

    assert result.success and result.agents_evacuated == 6
    last = table.sort_values("frame").groupby("id").tail(1)
    assert (last["x"] < 5).sum() == 3 and (last["x"] > 25).sum() == 3


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.stem)
def test_every_valid_file_runs_on_the_native_engine(path):
    data = read_valid(path.stem)
    with ScenarioRunner(Scenario(data), engine="native") as runner:
        runner.run_until(10.0)
        assert runner.result().evacuation_time == pytest.approx(10.0)


def test_staircase_acceptance_file_runs_unmodified():
    result, table = _run(read_valid("staircase"))

    assert result.metrics["status"] == "completed" and result.success
    assert result.agents_evacuated == 80
    for _, rows in table.sort_values("frame").groupby("id"):
        # In a crowd an agent may step back across a connector edge; the
        # order of first entry is what counts.
        first_entries = list(dict.fromkeys(rows["region"]))
        assert first_entries == ["upper", "stair_upper", "landing", "stair_lower", "ground"]


# --- Scenario views on several regions ---------------------------------------


def _labels(ax):
    return {t.get_text().split("\n")[0] for t in ax.texts if t.get_text()}


def test_plot_of_one_region_draws_what_lies_in_it():
    pytest.importorskip("matplotlib").use("Agg")
    scenario = Scenario(read_valid("staircase"))

    upper = scenario.plot(region="upper")
    stair = scenario.plot(region="stair_lower")

    assert _labels(upper) == {"office", "desk"}
    assert _labels(stair) == {"slow_on_stair"}


def test_plot_of_several_floors_draws_one_panel_per_floor():
    pytest.importorskip("matplotlib").use("Agg")
    scenario = Scenario(read_valid("staircase"))

    axes = scenario.plot()

    assert [ax.get_title().rsplit(" ", 1)[-1] for ax in axes] == ["ground", "upper", "landing"]
    ground, upper, landing = axes
    # A connector is drawn on the panel of the floor it starts from.
    assert _labels(ground) == {"street", "slow_on_stair"}
    assert _labels(upper) == {"office", "desk"}
    assert _labels(landing) == set()


def test_plot_of_several_floors_on_one_axes_is_refused():
    plt = pytest.importorskip("matplotlib.pyplot")
    _, ax = plt.subplots()
    with pytest.raises(ValueError, match="region"):
        Scenario(read_valid("staircase")).plot(ax=ax)


def test_summary_counts_a_density_on_a_connector():
    data = read_valid("staircase")
    stair = _rect(8.5, 6.2, 12.5, 8.8)
    data["start_areas"]["stair"] = {
        "region": "stair_lower",
        "boundary": stair,
        "initial": {"density": 1.0},
    }
    scenario = Scenario(data)
    expected = round(area_of(data, "stair_lower", stair))
    assert expected == 10

    agents = {entry["id"]: entry["agents"] for entry in scenario.list_start_areas()}

    assert agents["stair"] == expected
    assert "stair: 10 agents" in scenario.summary()


def test_plot_of_several_floors_splits_trajectories_by_region():
    pytest.importorskip("matplotlib").use("Agg")
    scenario = Scenario(read_valid("staircase"))
    with ScenarioRunner(scenario, engine="native", every_nth_frame=10) as runner:
        runner.run_until(60.0)
        result = runner.result()
    plain = [len(ax.lines) for ax in scenario.plot()]

    with_paths = [len(ax.lines) for ax in scenario.plot(trajectories=result)]

    ground, upper, _ = (paths - before for paths, before in zip(with_paths, plain, strict=True))
    assert upper == result.metrics["total_agents"]
    assert 0 < ground <= upper


CORRIDOR = "examples/assets/waiting-stage-corridor/scenario.json"
CORRIDOR_AREA = "jps-distributions_0"


TIGHT_AREA = [[0.5, 0.4], [2.0, 0.4], [2.0, 1.6], [0.5, 1.6]]


def _corridor_document():
    """The corridor example with a start area where one random try often falls short."""
    with open(CORRIDOR) as file:
        data = json.load(file)
    data["start_areas"][CORRIDOR_AREA]["boundary"] = TIGHT_AREA
    return data


@pytest.mark.parametrize("seed", range(42, 142))
def test_a_tight_start_area_is_filled_for_every_seed(seed):
    Engine(_corridor_document(), seed=seed, dt=None, writer=None)


def test_a_start_area_too_small_for_its_agents_names_the_counts():
    data = _corridor_document()
    data["start_areas"][CORRIDOR_AREA]["initial"]["number"] = 15

    with pytest.raises(ScenarioFormatError) as caught:
        Engine(data, seed=42, dt=None, writer=None)

    assert caught.value.path == f"start_areas.{CORRIDOR_AREA}"
    assert re.search(r"only \d+ of 15 agents could be placed", str(caught.value))
    assert "enlarge the start area" in str(caught.value)


@pytest.mark.parametrize(
    ("seed", "first"),
    [
        (42, [(1.58428245, 1.331506153), (1.098038751, 0.605014471), (1.088888271, 1.360057125)]),
        (43, [(1.300118556, 0.659141731), (1.647753421, 1.106658399), (0.807996941, 0.76266409)]),
    ],
)
def test_a_seed_placed_at_the_first_try_keeps_its_positions(seed, first):
    data = _corridor_document()
    start = StartArea(data, CORRIDOR_AREA, build_geometry(data), seed, 0)

    positions = start.initial_positions(6)

    assert [(round(x, 9), round(y, 9)) for x, y in positions[:3]] == first
