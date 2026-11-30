"""Population mixes, and the radius and desired speed each agent is drawn with.

A spawn area may carry ``parameters.population_mix``, a list of
``{"profile": id, "share": int}`` entries referencing the top-level
``population_profiles`` map. Resolved groups are attached to each area's
parameters under :data:`GROUPS_KEY`, which is derived state and is rebuilt
on every initialisation.

A v3 start area names its profiles with relative shares; they become whole
percentages (:func:`_percentages`) and resolved groups the samplers read.
"""

from __future__ import annotations

import json
import math
from importlib import resources
from typing import TypeGuard

import numpy as np

from .agent_parameters import _area_label, _area_params, _is_number
from .format_v3 import ScenarioFormatError

MIX_KEY = "population_mix"
GROUPS_KEY = "_population_groups"
SUPPORTED_DISTRIBUTIONS = ("constant", "gaussian")
PROFILE_FIELDS = ("radius", "desired_speed")


class PopulationMixError(ValueError):
    """A population mix or a referenced profile is invalid; the run does not start."""


def load_population_presets() -> dict:
    """The packaged population presets."""
    text = (
        resources.files("jupedsim_scenarios")
        .joinpath("assets/population_presets.json")
        .read_text(encoding="utf-8")
    )
    return json.loads(text)


def allocate_counts(shares: list[int], n: int) -> list[int]:
    """Split ``n`` agents by percentage shares using the largest remainder."""
    counts = [n * s // 100 for s in shares]
    remainders = [n * s - 100 * c for s, c in zip(shares, counts, strict=True)]
    order = sorted(range(len(shares)), key=lambda i: (-remainders[i], i))
    for i in order[: n - sum(counts)]:
        counts[i] += 1
    return counts


def _is_whole_share(share) -> TypeGuard[int]:
    return isinstance(share, int) and not isinstance(share, bool)


def _finite(value) -> bool:
    return _is_number(value) and math.isfinite(value)


def _check_profile_field(profile_id: str, profile: dict, field: str) -> None:
    prefix = f"population profile '{profile_id}': "
    spec = profile.get(field)
    if not isinstance(spec, dict):
        raise PopulationMixError(f"{prefix}{field} is missing")
    if "mean" not in spec or spec["mean"] is None:
        raise PopulationMixError(f"{prefix}{field}.mean is missing")
    if not spec.get("distribution"):
        raise PopulationMixError(f"{prefix}{field}.distribution is missing")
    name = spec["distribution"]
    if name not in SUPPORTED_DISTRIBUTIONS:
        raise PopulationMixError(
            f"{prefix}{field} distribution '{name}' is not supported (constant, gaussian)"
        )
    if not _finite(spec["mean"]) or spec["mean"] <= 0:
        raise PopulationMixError(f"{prefix}{field}.mean must be a finite number above 0")
    std = spec.get("std")
    if name == "gaussian" and std is not None and (not _finite(std) or std < 0):
        raise PopulationMixError(f"{prefix}{field}.std must be a finite number of at least 0")


def _check_profile(profile_id: str, profile) -> None:
    if not isinstance(profile, dict):
        raise PopulationMixError(f"population profile '{profile_id}': radius is missing")
    for field in PROFILE_FIELDS:
        _check_profile_field(profile_id, profile, field)


def _check_mix(label: str, mix, profiles: dict) -> None:
    if not isinstance(mix, list) or not mix:
        raise PopulationMixError(
            f"{label}: population_mix is empty; remove it to use the area's own radius and speed"
        )
    seen: set = set()
    total = 0
    for raw in mix:
        item: dict = raw if isinstance(raw, dict) else {}
        profile_id, share = item.get("profile"), item.get("share")
        if not _is_whole_share(share) or share < 1:
            raise PopulationMixError(
                f"{label}: share for '{profile_id}' is {share}; "
                "each share must be a whole number of at least 1"
            )
        if profile_id not in profiles:
            raise PopulationMixError(f"{label}: unknown population profile '{profile_id}'")
        if profile_id in seen:
            raise PopulationMixError(
                f"{label}: population profile '{profile_id}' is listed more than once"
            )
        seen.add(profile_id)
        total += share
    if total != 100:
        raise PopulationMixError(f"{label}: population shares total {total} %, must be 100 %")


def _mixes(data: dict):
    for key, entry in (data.get("distributions") or {}).items():
        mix = _area_params(entry).get(MIX_KEY)
        if mix is not None:
            yield _area_label(key, entry), mix


def validate_population(data: dict) -> None:
    """Reject invalid mixes and the profiles they reference before placement."""
    profiles = data.get("population_profiles") or {}
    checked: set = set()
    for label, mix in _mixes(data):
        _check_mix(label, mix, profiles)
        for item in mix:
            if item["profile"] in checked:
                continue
            _check_profile(item["profile"], profiles[item["profile"]])
            checked.add(item["profile"])


def _std(spec: dict):
    std = spec.get("std")
    return None if std is None else float(std)


def _group(item: dict, profile: dict) -> dict:
    radius, speed = profile["radius"], profile["desired_speed"]
    return {
        "profile": item["profile"],
        "share": item["share"],
        "radius": float(radius["mean"]),
        "radius_distribution": radius["distribution"],
        "radius_std": _std(radius),
        "v0": float(speed["mean"]),
        "v0_distribution": speed["distribution"],
        "v0_std": _std(speed),
    }


def _store_params(entry: dict, params: dict) -> None:
    if isinstance(entry.get("parameters"), str):
        entry["parameters"] = params


def resolve_groups(mix: list, profiles: dict) -> list[dict]:
    """Resolved groups of a validated mix, in mix order."""
    return [_group(item, profiles[item["profile"]]) for item in mix]


def attach_population_groups(data: dict) -> None:
    """Rebuild :data:`GROUPS_KEY` on every area from its current mix."""
    profiles = data.get("population_profiles") or {}
    for entry in (data.get("distributions") or {}).values():
        params = _area_params(entry)
        had_stale = params.pop(GROUPS_KEY, None) is not None
        mix = params.get(MIX_KEY)
        if mix:
            params[GROUPS_KEY] = resolve_groups(mix, profiles)
        if had_stale or mix:
            _store_params(entry, params)


def _distribution(spec: dict) -> dict:
    """The keys the samplers read from a sampled distribution."""
    return {key: spec[key] for key in ("distribution", "mean", "std") if key in spec}


def _complete_profile(name: str, profile: dict, model: dict) -> dict:
    """The profile with radius and desired speed; gaps come from agent_defaults."""
    defaults = model.get("agent_defaults", {})
    complete = {}
    for field in PROFILE_FIELDS:
        if field in profile:
            complete[field] = _distribution(profile[field])
        elif field in defaults:
            complete[field] = {"distribution": "constant", "mean": defaults[field]}
        else:
            raise ScenarioFormatError(
                f"agent_profiles.{name}", f"{field} is missing and has no agent default"
            )
    return complete


def _percentages(shares: list[float]) -> list[int]:
    """Whole percentages totalling 100, by largest remainder."""
    total = sum(shares)
    exact = [share / total * 100 for share in shares]
    floors = [math.floor(value + 1e-9) for value in exact]
    order = sorted(range(len(shares)), key=lambda i: (floors[i] - exact[i], i))
    for i in order[: 100 - sum(floors)]:
        floors[i] += 1
    return floors


def _get_max_agent_radius(params):
    """Get the radius used for placement spacing.

    Returns the mean radius for both constant and Gaussian distributions,
    matching the placement behavior of the Web-Based JuPedSim editor. A
    previous implementation used mean + 3*std as a safety margin for the
    Gaussian case; that turned out to be too conservative and rejected
    packings the editor accepts. Initial micro-overlaps from sampled
    radii above the mean are handled by the simulator's dynamics phase.
    """
    groups = params.get(GROUPS_KEY)
    if groups:
        return max(_effective_mean_radius(g) for g in groups)
    return params.get("radius", 0.2)


def _effective_mean_radius(group):
    """The mean radius the sampler uses for a population group."""
    if group.get("radius_distribution") == "gaussian" and group.get("radius_std"):
        return max(0.1, min(1.0, group["radius"]))
    return group["radius"]


_SPEED_ALIASES = (
    "desired_speed",
    "desired_speed_distribution",
    "desired_speed_std",
)


def _group_params(params, group):
    """Return ``params`` with radius and speed taken from a population group.

    The speed aliases are dropped so the group's ``v0`` is not shadowed by a
    legacy ``desired_speed`` on the same area.
    """
    merged = {k: v for k, v in params.items() if k not in _SPEED_ALIASES}
    merged.update(
        radius=group["radius"],
        radius_distribution=group["radius_distribution"],
        radius_std=group["radius_std"],
        v0=group["v0"],
        v0_distribution=group["v0_distribution"],
        v0_std=group["v0_std"],
    )
    return merged


def _sample_agent_values_with_profiles(params, n_agents, rng):
    """Per-agent radius, desired speed and profile id of ``n_agents`` agents.

    Areas with a population mix are sampled per profile group; a mix owns
    radius and speed, so fields of the same name on the area are ignored.
    Other areas are sampled flat. The profile list holds ``None`` for areas
    without a population mix.

    Per-arrival callers must use :func:`sample_flow_arrival_with_profile`:
    with a mix, ``n_agents=1`` always yields the largest-share profile.
    """
    groups = params.get(GROUPS_KEY)
    if not groups:
        radii, v0s = _sample_flat_values(params, n_agents, rng)
        return radii, v0s, [None] * n_agents
    if len(groups) == 1:
        radii, v0s = _sample_flat_values(_group_params(params, groups[0]), n_agents, rng)
        return radii, v0s, [groups[0].get("profile")] * n_agents
    counts = allocate_counts([g["share"] for g in groups], n_agents)
    labels = rng.permutation(np.repeat(np.arange(len(groups)), counts))
    radii, v0s = np.empty(n_agents), np.empty(n_agents)
    for gi, group in enumerate(groups):
        idx = np.flatnonzero(labels == gi)
        r, v = _sample_flat_values(_group_params(params, group), len(idx), rng)
        radii[idx], v0s[idx] = r, v
    return radii, v0s, [groups[gi].get("profile") for gi in labels]


def sample_flow_arrival(params, rng):
    """Draw one flow arrival's ``(radius, v0)``.

    With a mix of two or more groups the arrival first picks a profile from
    one uniform draw, then samples that profile; every other area keeps the
    flat single-agent stream.
    """
    radius, v0, _ = sample_flow_arrival_with_profile(params, rng)
    return radius, v0


def sample_flow_arrival_with_profile(params, rng):
    """Draw one flow arrival's ``(radius, v0, profile)``.

    ``profile`` is the population profile id, or ``None`` for an area
    without a population mix. Draws from ``rng`` exactly as
    :func:`sample_flow_arrival` does.
    """
    groups = params.get(GROUPS_KEY)
    if not groups or len(groups) < 2:
        radii, v0s, profiles = _sample_agent_values_with_profiles(params, 1, rng)
        return float(radii[0]), float(v0s[0]), profiles[0]
    u = rng.random_sample()
    cumulative = 0.0
    chosen = groups[-1]
    for group in groups:
        cumulative += group["share"] / 100
        if u < cumulative:
            chosen = group
            break
    radii, v0s = _sample_flat_values(_group_params(params, chosen), 1, rng)
    return float(radii[0]), float(v0s[0]), chosen.get("profile")


def _sample_flat_values(params, n_agents, rng):
    """Sample per-agent radius and desired-speed values from flat params.

    For Gaussian distributions the *mean* is clamped to a safe range
    BEFORE sampling and the samples themselves are then clipped — without
    the mean clamp, a mis-configured mean (e.g. radius=2.0) collapses the
    distribution onto the clip ceiling and destroys variance. Clamping
    the mean first preserves variance while staying inside JuPedSim's
    accepted range. Constant (non-Gaussian) values pass through
    unchanged so any radius or speed JuPedSim accepts is honored.

    Accepts ``desired_speed`` as an alias for ``v0`` (and
    ``desired_speed_distribution`` / ``desired_speed_std`` for the
    distribution variants) so the public Scenario API and the legacy
    flow-spawn config can share this function.
    """
    raw_radius = params.get("radius", 0.2)
    raw_v0 = params.get("desired_speed", params.get("v0", 1.2))

    if params.get("radius_distribution") == "gaussian" and params.get("radius_std"):
        # Why: [0.1, 1.0] m matches the radius range the Web-Based JuPedSim
        # editor exposes; clamping the mean first preserves variance (see
        # docstring) instead of collapsing samples onto the clip ceiling.
        mean_radius = max(0.1, min(1.0, raw_radius))
        radii = rng.normal(mean_radius, params["radius_std"], n_agents).clip(0.1, 1.0)
    else:
        radii = np.full(n_agents, raw_radius)

    v0_dist = params.get("desired_speed_distribution", params.get("v0_distribution"))
    v0_std = params.get("desired_speed_std", params.get("v0_std"))
    if v0_dist == "gaussian" and v0_std:
        # Why: [0.1, 5.0] m/s matches the editor's desired-speed range; mean
        # is clamped first for the same reason as radius above.
        mean_v0 = max(0.1, min(5.0, raw_v0))
        v0s = rng.normal(mean_v0, v0_std, n_agents).clip(0.1, 5.0)
    else:
        v0s = np.full(n_agents, raw_v0)

    return radii, v0s
