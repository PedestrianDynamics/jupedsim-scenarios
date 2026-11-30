"""Run every v3 scenario of the repository on both engines and compare them.

    .venv/bin/python scripts/compare_engines.py <output.json> [--only TEXT] [--seeds N]

Scenarios are the v3 files git tracks under ``tests/`` and ``examples/``,
except the ones in ``tests/format/invalid/``; files with the same content
run once. Each runs with its own seed and the ``N - 1`` seeds after it, on
``engine="old"`` and ``engine="native"``. A scenario the old engine refuses
("is not supported yet") runs on the native engine only.

Besides the counts and times of the run, the trajectory gives three
measurements: how long agents stay inside each waypoint with a waiting
time (and how much of it they stand still), when each arrival was created
against its due time, and which exit each evacuated agent left by (the
exit nearest to its last recorded position).

Evacuation times (mean and range) and the "diff" between the engines are
taken over the runs that completed; the status column counts the runs
that timed out, stopped incomplete or failed at set-up.

The raw results go to the output JSON; the tables are printed as Markdown.
This is a development tool, not part of the package.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import pathlib
import statistics
import subprocess
import sys
import time
from typing import Any

import numpy as np
from shapely.geometry import Point, Polygon

from jupedsim_scenarios import load_scenario, run_scenario
from jupedsim_scenarios.agents import initial_number
from jupedsim_scenarios.arrivals import arrival_times
from jupedsim_scenarios.format_v3 import ScenarioFormatError

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENGINES = ("old", "native")
# Below this speed (m/s), measured over STILL_WINDOW seconds, an agent inside
# a waypoint counts as standing still. The window hides a jitter of a step
# back and forth around the point an agent is held at.
STILL_SPEED = 0.1
STILL_WINDOW = 0.5
# Elapsed time is a multiple of dt; compare times with some slack.
SLACK = 1e-6


# -- scenarios ----------------------------------------------------------------


def _is_v3(path: pathlib.Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return False
    return isinstance(data, dict) and data.get("format_version") == 3


def discover(only: str | None) -> list[pathlib.Path]:
    """Tracked v3 scenario files, one per distinct content."""
    listed = subprocess.run(
        ["git", "ls-files", "tests", "examples"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    seen: set[str] = set()
    found = []
    for name in sorted(listed):
        path = ROOT / name
        if not name.endswith(".json") or name.startswith("tests/format/invalid/"):
            continue
        if only and only not in name:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen or not _is_v3(path):
            continue
        seen.add(digest)
        found.append(path)
    return found


def features(data: dict) -> list[str]:
    """Features of the document that the measurements look at."""
    marks = {
        "arrivals": any("arrivals" in a for a in data["start_areas"].values()),
        "wait": any("waiting_time" in w for w in data.get("waypoints", {}).values()),
        "throughput": any(
            "max_throughput" in spec
            for section in ("exits", "waypoints")
            for spec in data.get(section, {}).values()
        ),
        "routes": bool(data.get("routes")),
        "zones": bool(data.get("zones")),
        "several exits": len(data["exits"]) > 1,
    }
    return [name for name, present in marks.items() if present]


def declared_agents(data: dict) -> int:
    total = 0
    for area_id, area in data["start_areas"].items():
        total += initial_number(data, area_id, area)
        total += sum(window["number"] for window in area.get("arrivals", []))
    return total


# -- measurements -------------------------------------------------------------


def _polygon(area: dict) -> Polygon:
    return Polygon(area["boundary"])


def _in_region(table, region: str):
    """Rows of ``table`` in ``region``; all rows on a run without regions."""
    if "region" not in table.columns:
        return table
    return table[table["region"] == region]


def _inside(table, areas: list[dict]) -> np.ndarray:
    """Mask of the rows of ``table`` inside any of ``areas``."""
    mask = np.zeros(len(table), dtype=bool)
    for area in areas:
        rows = _in_region(table, area["region"])
        polygon = _polygon(area)
        hits = [polygon.contains(Point(x, y)) for x, y in zip(rows["x"], rows["y"], strict=True)]
        mask |= table.index.isin(rows.index[np.array(hits, dtype=bool)])
    return mask


def _speeds(table, step: float, periods: int) -> np.ndarray:
    """Speed of each row over the ``periods`` rows before it of the same agent."""
    ordered = table.sort_values(["id", "frame"])
    dx = ordered.groupby("id")["x"].diff(periods)
    dy = ordered.groupby("id")["y"].diff(periods)
    speed = np.hypot(dx, dy) / (periods * step)
    return speed.reindex(table.index).to_numpy()


def _wait_of(spec: dict, table, step: float) -> dict:
    """Time inside the waypoint per agent, time standing still and the jitter then."""
    mask = _inside(table, spec["areas"])
    inside = table[mask]
    declared = spec["waiting_time"]["mean"]
    if inside.empty:
        return {"agents": 0, "declared_mean": declared}
    window = max(1, round(STILL_WINDOW / step))
    still_mask = _speeds(table, step, window)[mask] < STILL_SPEED
    still = inside[still_mask]
    ids = inside["id"].unique()
    stretch = still.groupby("id")["frame"].agg(["min", "max"])
    entered = inside.groupby("id")["frame"].min().reindex(stretch.index)
    return {
        "agents": len(ids),
        "declared_mean": declared,
        "inside_mean": float(inside.groupby("id").size().mean() * step),
        "still_mean": float(still.groupby("id").size().reindex(ids, fill_value=0).mean() * step),
        # The last still frame is about when the agent leaves its hold point;
        # the first still frame lags the stop by about one window.
        "entry_to_release_mean": float(((stretch["max"] - entered) * step).mean())
        if len(stretch)
        else None,
        "stop_to_release_mean": float(((stretch["max"] - stretch["min"]) * step).mean())
        + window * step
        if len(stretch)
        else None,
        "still_step_speed_median": float(np.nanmedian(_speeds(table, step, 1)[mask][still_mask]))
        if still_mask.any()
        else None,
    }


def waits(data: dict, table, step: float) -> dict[str, dict]:
    """Per waypoint with a waiting time, what the trajectory shows of the wait."""
    return {
        name: _wait_of(spec, table, step)
        for name, spec in data.get("waypoints", {}).items()
        if "waiting_time" in spec
    }


def _first_rows(table):
    return table.sort_values(["frame", "id"]).groupby("id").head(1)


def _arrivals_of_area(data: dict, area_id: str, area: dict, firsts, step: float) -> dict:
    """Creation times of the arrivals of one start area against their due times."""
    rows = _in_region(firsts, area["region"])
    polygon = _polygon(area)
    hits = [polygon.contains(Point(x, y)) for x, y in zip(rows["x"], rows["y"], strict=True)]
    created = sorted(float(f) * step for f in rows["frame"][np.array(hits, dtype=bool)])
    created = created[initial_number(data, area_id, area) :]
    due = arrival_times(area["arrivals"])[: len(created)]
    # An agent created in a step is first written in the frame of the next step.
    dt = data["simulation"]["dt"]
    late = [c - d - (dt if c > 0 else 0.0) for c, d in zip(created, due, strict=True)]
    return {
        "declared": len(arrival_times(area["arrivals"])),
        "created": len(created),
        "first": created[0] if created else None,
        "last": created[-1] if created else None,
        "late_more_than_step": sum(1 for x in late if x > dt + SLACK),
        "max_late": max(late, default=0.0),
    }


def arrivals(data: dict, table, step: float) -> dict[str, dict]:
    """Per start area with arrivals: first, last and late creation times."""
    firsts = _first_rows(table)
    return {
        area_id: _arrivals_of_area(data, area_id, area, firsts, step)
        for area_id, area in data["start_areas"].items()
        if "arrivals" in area
    }


def _nearest_exit(data: dict, x: float, y: float, region: str | None) -> str:
    def distance(name: str) -> float:
        areas = data["exits"][name]["areas"]
        here = Point(x, y)
        return min(
            _polygon(a).distance(here) for a in areas if region is None or a["region"] == region
        )

    return min(data["exits"], key=distance)


def exit_split(data: dict, table, evacuated_ids: set[int]) -> dict[str, int]:
    """How many evacuated agents left by each exit, judged by their last position."""
    lasts = table.sort_values(["frame", "id"]).groupby("id").tail(1)
    lasts = lasts[lasts["id"].isin(evacuated_ids)]
    split = dict.fromkeys(data["exits"], 0)
    for row in lasts.itertuples():
        split[_nearest_exit(data, row.x, row.y, getattr(row, "region", None))] += 1
    return split


def _spread_across(areas: list[dict], points) -> float | None:
    """Standard deviation of ``points`` along the long side of the first exit area."""
    if len(points) < 2:
        return None
    box = _polygon(areas[0]).minimum_rotated_rectangle.exterior.coords
    sides = [np.subtract(box[i + 1], box[i]) for i in range(2)]
    axis = max(sides, key=np.linalg.norm)
    axis = axis / np.linalg.norm(axis)
    return float(np.std(np.asarray(points) @ axis))


def exit_spread(data: dict, table, evacuated_ids: set[int]) -> dict[str, float | None]:
    """Per exit, how widely the last positions of its agents spread across it (m)."""
    lasts = table.sort_values(["frame", "id"]).groupby("id").tail(1)
    lasts = lasts[lasts["id"].isin(evacuated_ids)]
    points: dict[str, list] = {name: [] for name in data["exits"]}
    for row in lasts.itertuples():
        points[_nearest_exit(data, row.x, row.y, getattr(row, "region", None))].append(
            (row.x, row.y)
        )
    return {name: _spread_across(data["exits"][name]["areas"], pts) for name, pts in points.items()}


def _evacuated_ids(table, remaining: int) -> set[int]:
    """Agents that left: all of them if none remains, else those gone before the last frame."""
    if remaining == 0:
        return set(table["id"])
    last_frame = table["frame"].max()
    still_there = set(table.loc[table["frame"] == last_frame, "id"])
    return set(table["id"]) - still_there


# -- runs ---------------------------------------------------------------------


def frame_stride(data: dict) -> int:
    """Write every step where creation and wait times are measured, else every tenth."""
    measured = {"arrivals", "wait"} & set(features(data))
    return 1 if measured else 10


def run_once(path: pathlib.Path, engine: str, seed: int) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    scenario = load_scenario(path)
    stride = frame_stride(data)
    started = time.perf_counter()
    try:
        result = run_scenario(scenario, seed=seed, every_nth_frame=stride, engine=engine)
    except ScenarioFormatError as error:
        if "not supported yet" in str(error):
            return {"refused": str(error)}
        return {"error": f"{type(error).__name__}: {error}"}
    except Exception as error:  # a failed run is a result to report, not a crash
        return {"error": f"{type(error).__name__}: {error}"}
    wall = time.perf_counter() - started
    try:
        table = result.trajectory_dataframe()
    finally:
        result.cleanup()
    step = result.dt * stride
    evacuated = _evacuated_ids(table, result.agents_remaining)
    return {
        "status": result.metrics["status"],
        "success": result.success,
        "evacuation_time": result.evacuation_time,
        "created": result.total_agents,
        "evacuated": result.agents_evacuated,
        "remaining": result.agents_remaining,
        "arrivals_not_created": result.arrivals_not_created,
        "wall_time": wall,
        "every_nth_frame": stride,
        "waits": waits(data, table, step),
        "arrivals": arrivals(data, table, step),
        "exits": exit_split(data, table, evacuated),
        "exit_spread": exit_spread(data, table, evacuated),
    }


def compare(path: pathlib.Path, seeds: int) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    own = int(data["simulation"]["seed"])
    record: dict[str, Any] = {
        "scenario": str(path.relative_to(ROOT)),
        "model": data["model"]["type"],
        "features": features(data),
        "declared": declared_agents(data),
        "seeds": [own + k for k in range(seeds)],
        "runs": {engine: [] for engine in ENGINES},
    }
    for engine in ENGINES:
        for seed in record["seeds"]:
            print(f"  {engine} seed {seed}", file=sys.stderr, flush=True)
            record["runs"][engine].append({"seed": seed, **run_once(path, engine, seed)})
    return record


# -- tables -------------------------------------------------------------------


def _refused(runs: list[dict]) -> bool:
    return any("refused" in run for run in runs)


def _span(values: list[float]) -> str:
    if not values:
        return "-"
    return f"{statistics.mean(values):.2f} [{min(values):.2f}, {max(values):.2f}]"


def _ran(runs: list[dict]) -> list[dict]:
    return [run for run in runs if "error" not in run]


def _completed(runs: list[dict]) -> list[dict]:
    """Runs that completed; times are compared on these only."""
    return [run for run in _ran(runs) if run["status"] == "completed"]


def _statuses(all_runs: list[dict]) -> str:
    """``completed`` if any run completed, then the count of each other outcome."""
    runs = _ran(all_runs)
    counts = collections.Counter(run["status"] for run in runs)
    counts["failed"] = len(all_runs) - len(runs)
    parts = ["completed"] if counts.pop("completed", 0) else []
    parts += [f"{n} {status}" for status, n in sorted(counts.items()) if n]
    return "/".join(parts)


def _cell(all_runs: list[dict]) -> dict[str, str]:
    runs = _ran(all_runs)
    times = [run["evacuation_time"] for run in _completed(all_runs)]
    return {
        "created": "/".join(sorted({str(run["created"]) for run in runs})),
        "evacuated": "/".join(sorted({str(run["evacuated"]) for run in runs})),
        "status": _statuses(all_runs),
        "time": _span(times),
        "wall": f"{statistics.mean(run['wall_time'] for run in runs):.2f}",
    }


def _mean_time(runs: list[dict]) -> float | None:
    times = [run["evacuation_time"] for run in _completed(runs)]
    return statistics.mean(times) if times else None


def relative_difference(record: dict) -> str:
    """(native - old) / old of the mean evacuation time of the completed runs."""
    old = _mean_time(record["runs"]["old"])
    native = _mean_time(record["runs"]["native"])
    if old is None or native is None:
        return "-"
    return f"{(native - old) / old:+.1%}"


def both_table(records: list[dict]) -> list[str]:
    lines = [
        "| scenario | agents | created old / native | evacuated old / native "
        "| status old / native | evac. time old (s) | evac. time native (s) | diff "
        "| wall old (s) | wall native (s) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for record in records:
        if _refused(record["runs"]["old"]):
            continue
        old, native = _cell(record["runs"]["old"]), _cell(record["runs"]["native"])
        lines.append(
            f"| {record['scenario']} | {record['declared']} "
            f"| {old['created']} / {native['created']} "
            f"| {old['evacuated']} / {native['evacuated']} "
            f"| {old['status']} / {native['status']} | {old['time']} | {native['time']} "
            f"| {relative_difference(record)} | {old['wall']} | {native['wall']} |"
        )
    return lines


def native_only_table(records: list[dict]) -> list[str]:
    lines = [
        "| scenario | agents | created | evacuated | status | evac. time (s) | wall (s) "
        "| old engine says |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for record in records:
        if not _refused(record["runs"]["old"]):
            continue
        native = _cell(record["runs"]["native"])
        reason = record["runs"]["old"][0]["refused"]
        lines.append(
            f"| {record['scenario']} | {record['declared']} | {native['created']} "
            f"| {native['evacuated']} | {native['status']} | {native['time']} "
            f"| {native['wall']} | {reason} |"
        )
    return lines


def wall_ratio(records: list[dict]) -> float:
    """Total native wall time over total old wall time, on scenarios both ran."""
    pairs = [r for r in records if not _refused(r["runs"]["old"])]
    old = sum(run["wall_time"] for r in pairs for run in _ran(r["runs"]["old"]))
    native = sum(run["wall_time"] for r in pairs for run in _ran(r["runs"]["native"]))
    return native / old


def median_wall_ratio(records: list[dict]) -> float:
    """Median over scenarios both ran of mean native over mean old wall time."""
    ratios = []
    for r in records:
        if _refused(r["runs"]["old"]):
            continue
        old = statistics.mean(run["wall_time"] for run in _ran(r["runs"]["old"]))
        native = statistics.mean(run["wall_time"] for run in _ran(r["runs"]["native"]))
        ratios.append(native / old)
    return statistics.median(ratios)


def failures(records: list[dict]) -> list[str]:
    return [
        f"failed: {record['scenario']} {engine} seed {run['seed']}: {run['error']}"
        for record in records
        for engine, runs in record["runs"].items()
        for run in runs
        if "error" in run
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=pathlib.Path, help="JSON file for the raw results")
    parser.add_argument("--only", help="run only scenarios whose path contains this text")
    parser.add_argument("--seeds", type=int, default=4, help="seeds per scenario (default 4)")
    args = parser.parse_args()
    if args.seeds < 1:
        parser.error("--seeds must be at least 1")
    paths = discover(args.only)
    if not paths:
        parser.error("no scenario matches")
    records = []
    for path in paths:
        print(path.relative_to(ROOT), file=sys.stderr, flush=True)
        records.append(compare(path, args.seeds))
    args.output.write_text(json.dumps(records, indent=1) + "\n", encoding="utf-8")
    print("\n".join(both_table(records)))
    print()
    print("\n".join(native_only_table(records)))
    print(f"\nwall-time ratio native / old, summed: {wall_ratio(records):.2f}")
    print(f"wall-time ratio native / old, median per scenario: {median_wall_ratio(records):.2f}")
    for line in failures(records):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
