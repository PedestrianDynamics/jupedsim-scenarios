"""Arrivals, profiles and route weights on the native engine."""

import math

import jupedsim as jps
import pytest
from format_helpers import bare_document, read_valid
from shapely.geometry import Point, Polygon

from jupedsim_scenarios import Scenario, ScenarioFormatError, run_scenario
from jupedsim_scenarios.arrivals import arrival_times
from jupedsim_scenarios.engine import Engine

DT = 0.01
# Holds one agent of radius 0.2 m: the centre needs 0.2 m wall clearance.
ONE_AGENT_BOX = [[1.0, 2.25], [1.5, 2.25], [1.5, 2.75], [1.0, 2.75]]
STRICT_ERROR = "strict arrival is not created at its due time"


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _constant(value):
    return {"distribution": "constant", "mean": value}


def _drive(data, until=math.inf, on_step=None):
    """Run the engine to ``until`` or its end; returns it."""
    engine = Engine(data, seed=None, dt=None, writer=None)
    if on_step:
        on_step(engine)
    while not engine.finished and engine.time < until - 1e-9:
        engine.step()
        if on_step:
            on_step(engine)
    return engine


def _creation_times(data, until=math.inf):
    """Each agent's creation time, in creation order."""
    created = {}

    def record(engine):
        for local in engine.agent_ids.values():
            created.setdefault(local, round(engine.time, 6))

    _drive(data, until, record)
    return [created[local] for local in sorted(created)]


def _slow_one_agent_area(arrivals):
    """two_windows with a start area for one agent, left at 0.1 m/s."""
    data = read_valid("two_windows")
    data["simulation"]["max_time"] = 60.0
    data["agent_profiles"] = {"slow": {"radius": _constant(0.2), "desired_speed": _constant(0.1)}}
    area = data["start_areas"]["source"]
    area["boundary"] = ONE_AGENT_BOX
    area["arrivals"] = arrivals
    area["profiles"] = [{"profile": "slow", "share": 1.0}]
    return data


# -- due times ----------------------------------------------------------------


def test_arrival_times_are_half_open_and_evenly_spaced():
    windows = [{"start": 0, "end": 5, "number": 5}, {"start": 65, "end": 70, "number": 5}]
    assert arrival_times(windows) == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]


def test_one_window_keeps_the_single_frequency_spacing():
    assert arrival_times([{"start": 0, "end": 8, "number": 30}]) == [
        k * (8 / 30) for k in range(30)
    ]


def test_no_arrival_between_two_windows():
    data = read_valid("two_windows")
    engine = Engine(data, seed=None, dt=None, writer=None)
    assert engine.counts()["declared"] == 10

    assert _creation_times(data, until=72) == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]


def test_windows_hold_on_a_route_too():
    data = read_valid("two_windows")
    data["routes"] = {"r": {"targets": ["main"]}}
    data["start_areas"]["source"]["routes"] = [{"route": "r", "weight": 1}]
    assert _creation_times(data, until=72) == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]


def test_a_run_between_windows_with_no_agent_left_goes_on():
    result = run_scenario(Scenario(read_valid("two_windows")))
    result.cleanup()
    assert result.success
    assert result.total_agents == 10
    assert result.metrics["evacuation_time"] > 69


# -- blocked arrivals -----------------------------------------------------------


def test_blocked_arrival_waits_and_never_comes_early():
    data = _slow_one_agent_area([{"start": 0, "end": 6, "number": 6}])
    due = arrival_times([{"start": 0, "end": 6, "number": 6}])
    created = _creation_times(data)
    assert len(created) > 1
    assert all(c >= d - 1e-9 for c, d in zip(created, due, strict=False))
    assert all(a < b for a, b in zip(created, created[1:], strict=False))
    assert any(c > d + 0.5 for c, d in zip(created, due, strict=False))


def test_a_blocked_arrival_keeps_the_values_of_its_draw():
    """An arrival that waits for room over several steps is created with the
    radius and desired speed drawn for its place in the queue."""
    from jupedsim_scenarios.agents import StartArea
    from jupedsim_scenarios.geometry import build_geometry

    data = _slow_one_agent_area([{"start": 0, "end": 6, "number": 6}])
    data["agent_profiles"]["slow"] = {
        "radius": {"distribution": "gaussian", "mean": 0.2, "std": 0.01},
        "desired_speed": {"distribution": "gaussian", "mean": 0.1, "std": 0.02},
    }
    seen = {}

    def record(engine):
        for agent_id, local in engine.agent_ids.items():
            if local not in seen:
                state = engine.simulation.agent(agent_id).state
                seen[local] = (engine.time, state.radius, state.desired_speed)

    engine = _drive(data, on_step=record)
    due = arrival_times([{"start": 0, "end": 6, "number": 6}])
    start = StartArea(data, "source", build_geometry(data), engine.seed, len(due))
    created = [seen[local] for local in sorted(seen)]
    assert len(created) > 1
    assert any(time > d + 0.5 for (time, _, _), d in zip(created, due, strict=False))
    for index, (_, radius, speed) in enumerate(created):
        draw = start.arrival_draw(index)
        assert radius == pytest.approx(draw.radius)
        assert speed == pytest.approx(draw.speed)
    assert len({radius for _, radius, _ in created}) > 1


def test_arrivals_still_waiting_at_max_time_are_not_counted():
    data = _slow_one_agent_area([{"start": 0, "end": 6, "number": 6}])
    data["simulation"]["max_time"] = 10.0
    result = run_scenario(Scenario(data), every_nth_frame=1)
    try:
        assert result.total_agents < 6
        assert result.total_agents == result.trajectory_dataframe()["id"].nunique()
        assert result.arrivals_not_created == 6 - result.total_agents
    finally:
        result.cleanup()


def test_run_with_arrivals_not_created_is_not_a_success():
    data = read_valid("two_windows")
    data["simulation"]["max_time"] = 30.0
    data["start_areas"]["source"]["initial"] = {"number": 3}
    data["start_areas"]["source"]["arrivals"] = [
        {"start": 0, "end": 5, "number": 5},
        {"start": 25, "end": 35, "number": 10},
    ]
    result = run_scenario(Scenario(data))
    result.cleanup()
    assert result.metrics["status"] == "timeout"
    assert result.success is False
    assert result.arrivals_not_created == 5
    assert result.total_agents == 13
    assert result.metrics["all_evacuated"] is False


def test_strict_window_fails_when_blocked_at_its_due_time():
    data = _slow_one_agent_area([{"start": 0, "end": 4, "number": 4, "strict": True}])
    with pytest.raises(RuntimeError, match=STRICT_ERROR):
        run_scenario(Scenario(data))


def test_strict_window_does_not_make_the_next_window_strict():
    data = _slow_one_agent_area(
        [{"start": 0, "end": 1, "number": 1, "strict": True}, {"start": 1, "end": 5, "number": 4}]
    )
    created = _creation_times(data, until=30)
    assert created[0] == 0
    assert any(c > d + 0.5 for c, d in zip(created[1:], [1, 2, 3, 4], strict=False))


def test_strict_arrival_behind_a_backlog_fails():
    # Non-strict arrivals due at 0, 1, 2 are created at about 0, 4 and 9 s,
    # so the strict arrival due at 5 s waits behind the one due at 2 s.
    data = _slow_one_agent_area(
        [{"start": 0, "end": 3, "number": 3}, {"start": 5, "end": 6, "number": 1, "strict": True}]
    )
    with pytest.raises(RuntimeError, match=rf"source: at time 5\.00s: a {STRICT_ERROR}"):
        run_scenario(Scenario(data))


def test_initial_and_arrivals_add_up():
    data = read_valid("two_windows")
    area = data["start_areas"]["source"]
    area["initial"] = {"number": 3}
    area["arrivals"] = [{"start": 5, "end": 7, "number": 2}, {"start": 20, "end": 22, "number": 2}]
    assert _creation_times(data, until=25) == [0, 0, 0, 5, 6, 20, 21]


def test_non_strict_window_below_one_step_spacing_waits_one_per_step():
    data = read_valid("two_windows")
    data["start_areas"]["source"]["boundary"] = _rect(1, 0.5, 9, 4.5)
    data["start_areas"]["source"]["arrivals"] = [{"start": 0, "end": 0.1, "number": 30}]
    due = arrival_times([{"start": 0, "end": 0.1, "number": 30}])
    created = _creation_times(data, until=1)
    assert created == [round(k * DT, 6) for k in range(30)]
    assert all(c >= d - 1e-9 for c, d in zip(created, due, strict=True))


def test_strict_window_below_one_step_spacing_is_rejected():
    data = read_valid("two_windows")
    data["start_areas"]["source"]["arrivals"] = [
        {"start": 0, "end": 0.1, "number": 30, "strict": True}
    ]
    with pytest.raises(
        ScenarioFormatError, match=r"apart, below the time step dt=0\.01 s"
    ) as caught:
        run_scenario(Scenario(data))
    assert caught.value.path == "start_areas.source.arrivals[0]"


def test_strict_spacing_is_checked_against_the_time_step_of_the_run():
    data = read_valid("two_windows")
    data["start_areas"]["source"]["arrivals"] = [
        {"start": 0, "end": 1, "number": 20, "strict": True}
    ]
    with pytest.raises(ScenarioFormatError, match=r"dt=0\.1 s"):
        run_scenario(Scenario(data), dt=0.1)


def test_a_strict_window_of_exactly_one_arrival_per_step_runs():
    # 0.29 / 29 is 0.009999999999999998 in floating point, one step of 0.01 s.
    data = read_valid("two_windows")
    data["start_areas"]["source"]["boundary"] = _rect(1, 0.5, 9, 4.5)
    data["start_areas"]["source"]["arrivals"] = [
        {"start": 0, "end": 0.29, "number": 29, "strict": True}
    ]
    assert len(_creation_times(data, until=0.5)) == 29


def _routed_arrivals(arrivals, boundary=None):
    """waiting_corridor (a start area with a route) with arrivals only."""
    data = read_valid("waiting_corridor")
    area = data["start_areas"]["hall"]
    area.pop("initial")
    area["arrivals"] = arrivals
    if boundary is not None:
        area["boundary"] = boundary
    return data


def test_strict_window_below_one_step_spacing_is_rejected_on_a_route():
    data = _routed_arrivals([{"start": 0, "end": 0.005, "number": 5, "strict": True}])
    with pytest.raises(ScenarioFormatError, match=r"hall\.arrivals\[0\]: strict window .* below"):
        run_scenario(Scenario(data))


def test_start_area_too_narrow_for_one_agent_stops_the_run():
    data = _routed_arrivals([{"start": 0, "end": 5, "number": 5}], boundary=_rect(1, 1, 4, 1.1))
    with pytest.raises(ScenarioFormatError, match="wide enough for one agent") as caught:
        run_scenario(Scenario(data))
    assert caught.value.path == "start_areas.hall"


def _failing_add(message):
    def add(self, location, **kwargs):
        raise jps.SimulationError(message)

    return add


def test_arrival_placement_error_other_than_no_room_propagates(monkeypatch):
    message = (
        "Model constraint violation: radius 9 not in allowed range, radius needs to be in (0,2]"
    )
    monkeypatch.setattr(jps.Simulation, "add_agent", _failing_add(message))
    with pytest.raises(ScenarioFormatError, match="not in allowed range") as caught:
        run_scenario(Scenario(read_valid("two_windows")))
    assert caught.value.path == "start_areas.source.arrivals"


def test_arrival_without_room_waits(monkeypatch):
    message = "Model constraint violation: Agent (1, 1) too close to agent (1, 1.1): distance 0.1"
    monkeypatch.setattr(jps.Simulation, "add_agent", _failing_add(message))
    data = read_valid("two_windows")
    data["simulation"]["max_time"] = 2.0
    data["start_areas"]["source"]["arrivals"] = [{"start": 0, "end": 5, "number": 5}]
    result = run_scenario(Scenario(data))
    result.cleanup()
    assert result.total_agents == 0
    assert result.arrivals_not_created == 5
    assert result.metrics["status"] == "timeout"


# -- what arrivals draw -----------------------------------------------------------


def _initial_and_arrivals(with_route):
    data = read_valid("two_windows")
    data["agent_profiles"] = {
        "p": {
            "radius": _constant(0.2),
            "desired_speed": {"distribution": "gaussian", "mean": 1.3, "std": 0.2},
        }
    }
    area = data["start_areas"]["source"]
    area["profiles"] = [{"profile": "p", "share": 1.0}]
    area["initial"] = {"number": 3}
    area["arrivals"] = [{"start": 5, "end": 8, "number": 3}]
    if with_route:
        data["routes"] = {"r": {"targets": ["main"]}}
        area["routes"] = [{"route": "r", "weight": 1}]
    return data


def _own_speeds(data, until):
    """Each agent's desired speed at its creation, in creation order."""
    speeds = {}

    def record(engine):
        for agent in engine.simulation.agents():
            speeds.setdefault(engine.agent_ids[agent.id], agent.state.desired_speed)

    _drive(data, until, record)
    return [speeds[local] for local in sorted(speeds)]


@pytest.mark.parametrize("with_route", [True, False], ids=["routes", "nearest_exit"])
def test_initial_agents_and_arrivals_draw_apart(with_route):
    data = _initial_and_arrivals(with_route)
    speeds = _own_speeds(data, until=9)
    assert len(speeds) == 6
    assert speeds[:3] != speeds[3:]
    assert _own_speeds(data, until=9) == speeds


def _release_waits(data, until):
    """Per agent in creation order: time from creation to its first step with a speed."""
    created, released = {}, {}

    def record(engine):
        for agent in engine.simulation.agents():
            local = engine.agent_ids[agent.id]
            created.setdefault(local, engine.time)
            if agent.state.desired_speed > 0:
                released.setdefault(local, engine.time)

    _drive(data, until, record)
    return [round(released.get(i, math.inf) - created[i], 9) for i in sorted(created)]


def _arrivals_with_premovement():
    data = read_valid("two_windows")
    area = data["start_areas"]["source"]
    area["initial"] = {"number": 2}
    area["premovement"] = {"distribution": "uniform", "a": 10.0, "b": 10.5}
    return data


def test_arrivals_wait_their_premovement_from_creation():
    data = _arrivals_with_premovement()
    waits = _release_waits(data, until=82)
    assert len(waits) == 12
    assert all(10.0 - 1e-9 <= w <= 10.5 + DT for w in waits)
    assert len(set(waits)) > 1


def test_premovement_is_the_same_on_a_second_run_and_after_another_scenario():
    data = _arrivals_with_premovement()
    first = _release_waits(data, until=82)
    assert _release_waits(data, until=82) == first
    other = read_valid("waiting_corridor")
    other["simulation"]["max_time"] = 5.0
    run_scenario(Scenario(other)).cleanup()
    assert _release_waits(data, until=82) == first


def _open_floor(model="CollisionFreeSpeedModel"):
    """A 30 m by 30 m floor with an exit on each side."""
    data = bare_document(30, 30, max_time=40)
    data["model"]["type"] = model
    data["exits"] = {
        "west": {"areas": [{"region": "floor", "boundary": _rect(0, 10, 1, 20)}]},
        "east": {"areas": [{"region": "floor", "boundary": _rect(29, 10, 30, 20)}]},
    }
    data["routes"] = {"w": {"targets": ["west"]}, "e": {"targets": ["east"]}}
    data["start_areas"] = {
        "crowd": {
            "region": "floor",
            "boundary": _rect(5, 2, 25, 28),
            "routes": [{"route": "w", "weight": 3}, {"route": "e", "weight": 1}],
        }
    }
    return data


def _west_share(engine):
    exits = [agent.targets[-1] for agent in engine._agents.values()]
    return exits.count("west") / len(exits)


def test_initial_agents_take_routes_by_weight():
    data = _open_floor()
    data["start_areas"]["crowd"]["initial"] = {"number": 400}
    engine = Engine(data, seed=None, dt=None, writer=None)
    assert len(engine.agent_ids) == 400
    assert _west_share(engine) == pytest.approx(0.75, abs=0.05)


def test_arrivals_take_routes_by_weight():
    data = _open_floor()
    data["start_areas"]["crowd"]["arrivals"] = [{"start": 0, "end": 4, "number": 400}]
    chosen = {}

    def record(engine):
        for agent_id, agent in engine._agents.items():
            chosen.setdefault(engine.agent_ids[agent_id], agent.targets[-1])

    _drive(data, until=4.5, on_step=record)
    assert len(chosen) == 400
    assert list(chosen.values()).count("west") / 400 == pytest.approx(0.75, abs=0.05)


def _two_profiles(data, area):
    data["agent_profiles"] = {
        "small": {"radius": _constant(0.15), "desired_speed": _constant(1.2)},
        "large": {"radius": _constant(0.25), "desired_speed": _constant(1.2)},
    }
    area["profiles"] = [{"profile": "small", "share": 3}, {"profile": "large", "share": 1}]


def _small_share(radii):
    return sum(1 for r in radii if r == pytest.approx(0.15)) / len(radii)


def test_arrivals_take_profiles_by_share():
    data = _open_floor()
    area = data["start_areas"]["crowd"]
    area["arrivals"] = [{"start": 0, "end": 4, "number": 400}]
    _two_profiles(data, area)
    radii = {}

    def record(engine):
        for agent in engine.simulation.agents():
            radii.setdefault(engine.agent_ids[agent.id], agent.state.radius)

    _drive(data, until=4.5, on_step=record)
    assert len(radii) == 400
    assert _small_share(list(radii.values())) == pytest.approx(0.75, abs=0.05)


# -- per-agent model fields in a profile ---------------------------------------------


def _profile_with_time_gap(area_spec):
    data = bare_document(20, 10, max_time=30)
    data["exits"] = {"door": {"areas": [{"region": "floor", "boundary": _rect(19, 4, 20, 6)}]}}
    data["model"]["agent_defaults"] = {"time_gap": 0.8}
    data["agent_profiles"] = {
        "careful": {
            "radius": _constant(0.25),
            "desired_speed": _constant(1.0),
            "time_gap": {"distribution": "gaussian", "mean": 2.0, "std": 0.1},
        },
        "plain": {"radius": _constant(0.15), "desired_speed": _constant(1.0)},
    }
    data["start_areas"] = {
        "hall": {
            "region": "floor",
            "boundary": _rect(1, 1, 9, 9),
            "profiles": [{"profile": "careful", "share": 1}, {"profile": "plain", "share": 1}],
            **area_spec,
        }
    }
    return data


@pytest.mark.parametrize(
    "area_spec",
    [{"initial": {"number": 20}}, {"arrivals": [{"start": 0, "end": 2, "number": 20}]}],
    ids=["initial", "arrivals"],
)
def test_agents_of_a_profile_carry_its_per_agent_field(area_spec):
    gaps = {}

    def record(engine):
        for agent in engine.simulation.agents():
            gaps.setdefault(engine.agent_ids[agent.id], (agent.state.radius, agent.state.time_gap))

    _drive(_profile_with_time_gap(area_spec), until=2.5, on_step=record)
    careful = [gap for radius, gap in gaps.values() if radius == pytest.approx(0.25)]
    plain = [gap for radius, gap in gaps.values() if radius == pytest.approx(0.15)]
    assert len(careful) + len(plain) == 20
    assert careful and plain
    assert all(1.5 < gap < 2.5 for gap in careful)
    assert len(set(careful)) > 1
    assert plain == [pytest.approx(0.8)] * len(plain)


def test_gaussian_per_agent_fields_stay_inside_the_model_range():
    data = bare_document(30, 30, max_time=10)
    data["exits"] = {"door": {"areas": [{"region": "floor", "boundary": _rect(29, 10, 30, 20)}]}}
    data["agent_profiles"] = {
        "p": {
            "radius": _constant(0.15),
            "desired_speed": _constant(1.0),
            "time_gap": {"distribution": "gaussian", "mean": 0.2, "std": 0.5},
        }
    }
    data["start_areas"] = {
        "hall": {
            "region": "floor",
            "boundary": _rect(2, 2, 27, 27),
            "profiles": [{"profile": "p", "share": 1}],
            "initial": {"number": 300},
        }
    }
    engine = Engine(data, seed=None, dt=None, writer=None)
    gaps = [agent.state.time_gap for agent in engine.simulation.agents()]
    assert len(gaps) == 300
    assert min(gaps) == pytest.approx(0.1)
    assert max(gaps) > 0.5


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("mass", "not a per-agent field of CollisionFreeSpeedModel"),
        ("speed", "not a per-agent field of CollisionFreeSpeedModel"),
    ],
)
def test_a_profile_field_the_model_does_not_have_names_itself(field, message):
    data = _profile_with_time_gap({"initial": {"number": 4}})
    data["agent_profiles"]["plain"][field] = _constant(1.0)
    with pytest.raises(ScenarioFormatError, match=message) as caught:
        run_scenario(Scenario(data))
    assert caught.value.path == f"agent_profiles.plain.{field}"


@pytest.mark.parametrize(
    ("time_gap", "area_spec"),
    [
        (_constant(0.05), {"initial": {"number": 3}}),
        (_constant(0.05), {"arrivals": [{"start": 2, "end": 4, "number": 2}]}),
        ({"distribution": "gaussian", "mean": -1.0, "std": 0.01}, {"initial": {"number": 3}}),
    ],
    ids=["constant-initial", "constant-arrivals", "gaussian-mean"],
)
def test_a_profile_field_out_of_range_is_rejected_at_set_up(time_gap, area_spec):
    data = _profile_with_time_gap(area_spec)
    data["agent_profiles"]["careful"]["time_gap"] = time_gap
    with pytest.raises(ScenarioFormatError, match=r"outside \[0\.1, 10\]") as caught:
        Engine(data, seed=None, dt=None, writer=None)
    assert caught.value.path == "agent_profiles.careful.time_gap"


def test_an_agent_default_out_of_range_is_rejected_at_set_up():
    data = _profile_with_time_gap({"arrivals": [{"start": 2, "end": 4, "number": 2}]})
    data["model"]["agent_defaults"]["time_gap"] = 20.0
    with pytest.raises(ScenarioFormatError, match=r"outside \[0\.1, 10\]") as caught:
        Engine(data, seed=None, dt=None, writer=None)
    assert caught.value.path == "model.agent_defaults.time_gap"


def test_a_model_level_parameter_in_a_profile_names_itself():
    data = _profile_with_time_gap({"initial": {"number": 4}})
    data["model"]["type"] = "CollisionFreeSpeedModelTordeux2016"
    data["agent_profiles"]["plain"]["strength_neighbor_repulsion"] = _constant(1.0)
    with pytest.raises(ScenarioFormatError, match="is a model-level parameter") as caught:
        run_scenario(Scenario(data))
    assert caught.value.path == "agent_profiles.plain.strength_neighbor_repulsion"


def test_a_profile_field_of_another_model_applies_to_that_model():
    data = _profile_with_time_gap({"initial": {"number": 4}})
    data["model"]["type"] = "SocialForceModel"
    data["model"].pop("agent_defaults")
    del data["agent_profiles"]["careful"]["time_gap"]
    data["agent_profiles"]["careful"]["mass"] = _constant(60.0)
    engine = Engine(data, seed=None, dt=None, writer=None)
    masses = {
        round(agent.state.radius, 2): agent.state.mass for agent in engine.simulation.agents()
    }
    assert masses == {0.25: pytest.approx(60.0), 0.15: pytest.approx(80.0)}


# -- zones and own speeds ---------------------------------------------------------


def test_a_zone_scales_each_agents_own_sampled_speed():
    data = bare_document(40, 6, max_time=60)
    data["exits"] = {"main": {"areas": [{"region": "floor", "boundary": _rect(39, 0, 40, 6)}]}}
    data["agent_profiles"] = {
        "p": {
            "radius": _constant(0.2),
            "desired_speed": {"distribution": "gaussian", "mean": 1.3, "std": 0.3},
        }
    }
    zone = _rect(15, 0, 25, 6)
    data["zones"] = {"slow": {"region": "floor", "speed_factor": 0.5, "boundary": zone}}
    data["start_areas"] = {
        "hall": {
            "region": "floor",
            "boundary": _rect(1, 0.5, 6, 5.5),
            "profiles": [{"profile": "p", "share": 1}],
            "initial": {"number": 6},
            "arrivals": [{"start": 1, "end": 4, "number": 6}],
        }
    }
    deep = Polygon(zone).buffer(-0.5)
    own, inside = {}, {}

    def record(engine):
        for agent in engine.simulation.agents():
            local = engine.agent_ids[agent.id]
            own.setdefault(local, agent.state.desired_speed)
            if deep.contains(Point(agent.location.x, agent.location.y)):
                inside.setdefault(local, agent.state.desired_speed)

    _drive(data, on_step=record)
    assert len(inside) == 12
    assert len(set(own.values())) == 12
    assert all(inside[i] == pytest.approx(0.5 * own[i]) for i in inside)


# -- counts at max_time ---------------------------------------------------------------


def test_a_timeout_with_agents_waiting_queued_and_not_created_adds_up():
    data = bare_document(30, 6, max_time=12)
    data["exits"] = {
        "main": {
            "areas": [{"region": "floor", "boundary": _rect(29, 2, 30, 4)}],
            "max_throughput": 0.2,
        }
    }
    data["waypoints"] = {
        "desk": {
            "areas": [{"region": "floor", "boundary": _rect(12, 0.5, 14, 5.5)}],
            "waiting_time": _constant(1000.0),
        }
    }
    data["routes"] = {"wait": {"targets": ["desk", "main"]}, "go": {"targets": ["main"]}}
    data["start_areas"] = {
        "waiters": {
            "region": "floor",
            "boundary": _rect(8, 1, 11, 5),
            "initial": {"number": 3},
            "routes": [{"route": "wait", "weight": 1}],
        },
        "leavers": {
            "region": "floor",
            "boundary": _rect(22, 1, 26, 5),
            "initial": {"number": 6},
            "routes": [{"route": "go", "weight": 1}],
        },
        "late": {
            "region": "floor",
            "boundary": _rect(1, 1, 4, 5),
            "arrivals": [{"start": 10, "end": 20, "number": 5}],
        },
    }
    engine = _drive(data)
    counts = engine.counts()
    assert engine.time >= 12 - 1e-9
    assert engine._holds._release_at  # agents still waiting at the desk
    assert any(gate.queue for gate in engine._holds._gates.values())
    assert counts["arrivals_not_created"] > 0
    assert counts["declared"] == 14
    assert counts["declared"] == counts["created"] + counts["arrivals_not_created"]
    assert counts["created"] == counts["evacuated"] + counts["remaining"]

    result = run_scenario(Scenario(data))
    result.cleanup()
    assert result.metrics["status"] == "timeout"
    assert result.success is False
    assert result.total_agents + result.arrivals_not_created == 14
    assert result.agents_evacuated + result.agents_remaining == result.total_agents
