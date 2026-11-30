"""Full-trajectory hash used by the golden-run comparison.

The web app's backend and this library must produce the same trajectory
for the same fixture, seed and dt. Both sides hash their HDF5 output
with this function and compare the digests.

Agent ids are normalised before hashing: jupedsim numbers agents with a
process-global counter, so the same run yields ids 1..N in a fresh
process and K+1..K+N in a long-lived one (the app's backend). Ids are
therefore replaced by their rank in order of first appearance
(ordered by frame, then id), starting at 0.

A file of one region hashes ``frame,rank,x,y`` rows. A file of several
regions hashes the rows of all of them, each with its region id appended
(``frame,rank,x,y,region``), so that every floor counts.
"""

from __future__ import annotations

import hashlib
import pathlib

import jupedsim as jps
import numpy as np


def hash_trajectory(trajectory_path: str | pathlib.Path) -> str:
    """SHA-256 over ``(frame, rank, round(x, 4), round(y, 4)[, region])`` rows ordered by frame, id."""
    trajectory = load_trajectory(trajectory_path)
    data = np.sort(trajectory["data"], order=["frame", "id"])
    suffixes = [f",{int(r)}" for r in data["region"].tolist()] if trajectory["regions"] > 1 else None
    rows = zip(
        data["frame"].tolist(), data["id"].tolist(), data["x"].tolist(), data["y"].tolist(), strict=True
    )
    ranks: dict[int, int] = {}
    digest = hashlib.sha256()
    for index, (frame, agent_id, x, y) in enumerate(rows):
        rank = ranks.setdefault(int(agent_id), len(ranks))
        suffix = suffixes[index] if suffixes else ""
        digest.update(f"{int(frame)},{rank},{round(x, 4):.4f},{round(y, 4):.4f}{suffix}\n".encode())
    return digest.hexdigest()


def _with_region(data: np.ndarray, region_id: int) -> np.ndarray:
    fields = [(name, data.dtype[name]) for name in data.dtype.names]
    out = np.empty(len(data), dtype=[*fields, ("region", "i8")])
    for name in data.dtype.names:
        out[name] = data[name]
    out["region"] = region_id
    return out


def load_trajectory(trajectory_path: str | pathlib.Path) -> dict:
    """``{"fps": ..., "regions": <count>, "data": <records with frame, id, x, y, region>}``
    of all regions."""
    with jps.Hdf5TrajectoryLoader(pathlib.Path(trajectory_path)) as loader:
        region_ids = loader.load_region_ids()
        results = {r: loader.load_region_trajectory(r) for r in region_ids}
    data = np.concatenate([_with_region(res["frame"]["data"], r) for r, res in results.items()])
    fps = float(results[region_ids[0]]["fps"])
    return {"fps": fps, "regions": len(region_ids), "data": data}
