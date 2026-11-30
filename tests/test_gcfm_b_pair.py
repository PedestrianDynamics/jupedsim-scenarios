"""The generalized centrifugal force model gets b_max at or above b_min per agent.

JuPedSim refuses an agent whose ``b_max`` lies outside ``[b_min, 2]``.
Gaussian draws are clipped each field on its own, so the library uses the
larger of the agent's two values for ``b_max``, without drawing again.
"""

import pytest
from format_helpers import bare_document

from jupedsim_scenarios import agents, validate_agent_parameters
from jupedsim_scenarios.agents import StartArea
from jupedsim_scenarios.engine import Engine
from jupedsim_scenarios.geometry import build_geometry

GCFM = "GeneralizedCentrifugalForceModel"


def _gauss(mean, std=0.1):
    return {"distribution": "gaussian", "mean": mean, "std": std}


def _document(profile: dict, defaults: dict | None = None, number: int = 20) -> dict:
    data = bare_document(20, 5, max_time=1)
    data["model"] = {
        "type": GCFM,
        "agent_defaults": {"radius": 0.2, "desired_speed": 1.2, **(defaults or {})},
    }
    data["agent_profiles"] = {"p": profile}
    data["exits"] = {"main": {"areas": [{"region": "floor", "boundary": _rect(19, 2, 20, 3)}]}}
    data["start_areas"] = {
        "hall": {
            "region": "floor",
            "boundary": _rect(1, 0.5, 9, 4.5),
            "initial": {"number": number},
            "profiles": [{"profile": "p", "share": 1}],
        }
    }
    return data


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _draws(data, seed=3):
    start = StartArea(data, "hall", build_geometry(data), seed, 0)
    return [draw.fields for draw in start.initial_draws(200)]


def _raw_draws(data, monkeypatch, seed=3):
    """The draws with the pair left as drawn."""
    with monkeypatch.context() as patch:
        patch.setattr(agents, "_b_pair", lambda fields, base: fields)
        return _draws(data, seed)


def test_a_gaussian_b_max_with_the_default_b_min_sets_up_on_every_seed():
    data = _document({"b_max": _gauss(0.4)})
    # Placement spaces agents by radius, which a GCFM body does not use;
    # a wide spacing keeps the drawn bodies apart.
    data["model"]["agent_defaults"]["radius"] = 0.4
    for seed in range(200):
        engine = Engine(data, seed=seed, dt=None, writer=None)
        for _ in range(3):
            engine.step()


def test_both_drawn_b_max_is_the_larger_of_the_two(monkeypatch):
    data = _document({"b_min": _gauss(0.4), "b_max": _gauss(0.4)})
    raw = _raw_draws(data, monkeypatch)
    used = _draws(data)

    assert any(r["b_max"] < r["b_min"] for r in raw)
    for r, u in zip(raw, used, strict=True):
        assert u == {"b_min": r["b_min"], "b_max": max(r["b_min"], r["b_max"])}


def test_only_b_max_drawn_is_raised_to_the_default_b_min(monkeypatch):
    data = _document({"b_max": _gauss(0.4)}, defaults={"b_min": 0.3})
    raw = _raw_draws(data, monkeypatch)
    used = _draws(data)

    assert any(r["b_max"] < 0.3 for r in raw)
    for r, u in zip(raw, used, strict=True):
        assert u == {"b_max": max(0.3, r["b_max"])}


def test_only_b_min_drawn_raises_the_default_b_max(monkeypatch):
    data = _document({"b_min": _gauss(0.4)})
    raw = _raw_draws(data, monkeypatch)
    used = _draws(data)

    assert any(r["b_min"] > 0.4 for r in raw)
    for r, u in zip(raw, used, strict=True):
        expected = {"b_min": r["b_min"]}
        if r["b_min"] > 0.4:
            expected["b_max"] = r["b_min"]
        assert u == expected


def test_a_valid_pair_keeps_its_draws(monkeypatch):
    data = _document({"b_min": _gauss(0.2, 0.01), "b_max": _gauss(0.8, 0.01)})

    assert _draws(data) == _raw_draws(data, monkeypatch)


def test_agent_defaults_pair_is_not_checked_when_every_profile_sets_both():
    constant = {"distribution": "constant"}
    profile = {"b_min": {**constant, "mean": 0.2}, "b_max": {**constant, "mean": 0.4}}
    data = _document(profile, defaults={"b_min": 0.5, "b_max": 0.3})

    validate_agent_parameters(data)
    Engine(data, seed=1, dt=None, writer=None).step()


def test_agent_defaults_pair_is_checked_when_a_start_area_uses_it():
    data = _document({}, defaults={"b_min": 0.5, "b_max": 0.3})
    del data["start_areas"]["hall"]["profiles"]

    with pytest.raises(ValueError, match="b_max 0.3 is below b_min 0.5"):
        validate_agent_parameters(data)


def test_agent_defaults_pair_is_checked_for_a_profile_that_inherits_it():
    data = _document({"b_min": {"distribution": "constant", "mean": 0.2}}, {"b_max": 0.1})

    with pytest.raises(ValueError, match="b_max 0.1 is below b_min 0.2") as excinfo:
        validate_agent_parameters(data)
    assert excinfo.value.path == "agent_profiles.p.b_min"
