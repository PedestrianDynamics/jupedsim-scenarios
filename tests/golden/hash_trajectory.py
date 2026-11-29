"""Full-trajectory hash used by the golden-run comparison.

The web app's backend and this library must produce the same trajectory
for the same fixture, seed and dt. Both sides hash their HDF5 output
with this function and compare the digests.

Agent ids are normalised before hashing: jupedsim numbers agents with a
process-global counter, so the same run yields ids 1..N in a fresh
process and K+1..K+N in a long-lived one (the app's backend). Ids are
therefore replaced by their rank in order of first appearance
(ordered by frame, then id), starting at 0.
"""

from __future__ import annotations

import hashlib
import pathlib

import jupedsim as jps
import numpy as np


def hash_trajectory(trajectory_path: str | pathlib.Path) -> str:
    """SHA-256 over ``(frame, rank, round(x, 4), round(y, 4))`` rows ordered by frame, id."""
    data = np.sort(load_trajectory(trajectory_path)["data"], order=["frame", "id"])
    rows = zip(
        data["frame"].tolist(), data["id"].tolist(), data["x"].tolist(), data["y"].tolist(), strict=True
    )
    ranks: dict[int, int] = {}
    digest = hashlib.sha256()
    for frame, agent_id, x, y in rows:
        rank = ranks.setdefault(int(agent_id), len(ranks))
        digest.update(f"{int(frame)},{rank},{round(x, 4):.4f},{round(y, 4):.4f}\n".encode())
    return digest.hexdigest()


def load_trajectory(trajectory_path: str | pathlib.Path) -> dict:
    """``{"fps": ..., "data": <records with frame, id, x, y>}`` of the only region."""
    with jps.Hdf5TrajectoryLoader(pathlib.Path(trajectory_path)) as loader:
        result = loader.load_region_trajectory(loader.load_region_ids()[0])
    return {"fps": float(result["fps"]), "data": result["frame"]["data"]}
