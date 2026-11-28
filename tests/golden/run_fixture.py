"""Run one golden fixture in a fresh process.

A fresh process per fixture keeps the run independent of jupedsim's
process-global agent-id counter, which seeds part of the flow-spawn and
direct-steering randomness.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

_RUN = """
import json, sys
from jupedsim_scenarios import load_scenario, run_scenario

fixture, seed, dt, out = sys.argv[1:5]
result = run_scenario(
    load_scenario(fixture),
    seed=int(seed),
    dt=float(dt) if dt else None,
    every_nth_frame=10,
    output_path=out,
)
if not result.success:
    sys.exit(f"simulation failed: {result.metrics.get('message', 'unknown')}")
print(json.dumps({"evacuation_time": result.evacuation_time}))
"""


def run_fixture(
    fixture_dir: pathlib.Path,
    *,
    seed: int,
    dt: float | None,
    output_path: pathlib.Path,
) -> dict:
    """Run ``fixture_dir`` with ``run_scenario`` and return the summary JSON."""
    cmd = [
        sys.executable,
        "-c",
        _RUN,
        str(fixture_dir),
        str(seed),
        "" if dt is None else str(dt),
        str(output_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"{fixture_dir.name}: exit {proc.returncode}\n{proc.stderr}")
    summary_line = next(line for line in reversed(proc.stdout.splitlines()) if line.startswith("{"))
    return json.loads(summary_line)
