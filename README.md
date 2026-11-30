# jupedsim-scenarios

[![CI](https://github.com/PedestrianDynamics/jupedsim-scenarios/actions/workflows/ci.yml/badge.svg)](https://github.com/PedestrianDynamics/jupedsim-scenarios/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/jupedsim-scenarios.svg)](https://pypi.org/project/jupedsim-scenarios/)
[![Python versions](https://img.shields.io/pypi/pyversions/jupedsim-scenarios.svg)](https://pypi.org/project/jupedsim-scenarios/)
[![Downloads](https://static.pepy.tech/badge/jupedsim-scenarios/month)](https://pepy.tech/project/jupedsim-scenarios)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Checked with mypy](https://www.mypy-lang.org/static/mypy_badge.svg)](https://mypy-lang.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Python toolkit for running and sweeping
[JuPedSim](https://www.jupedsim.org/) scenarios authored in the
[Web-Based JuPedSim](https://github.com/PedestrianDynamics/jupedsim-web-community)
editor. The trajectories it writes are analysed with
[PedPy](https://pedpy.readthedocs.io/).

> **Intro video (3 min):**
> [![Watch the intro](https://img.youtube.com/vi/GqVUDMuoSmc/0.jpg)](https://youtu.be/GqVUDMuoSmc?si=qWKOeAVCzjG1vg60)

## Install

```bash
pip install jupedsim-scenarios
```

The `main` branch needs JuPedSim 2.0, which is not on PyPI yet. Until it
is, install a JuPedSim 2.0 build first and then this library from a
clone. The last release on PyPI (0.11.0) runs on JuPedSim 1.4.

For development from a clone:

```bash
pip install -e ".[dev]"
```

## Single-run usage

```python
from jupedsim_scenarios import load_scenario, run_scenario

scenario = load_scenario("my_scenario.zip")
result = run_scenario(scenario, seed=42)
print(result.evacuation_time)
print(result.trajectory_file)  # the HDF5 trajectory, as written by JuPedSim
result.cleanup()
```

`result.trajectory_dataframe()` returns the trajectory as a pandas
DataFrame with the columns `frame, id, x, y, z, region`; agent ids are
1..N in the order the agents of the run were created. pandas is not
installed with the library; it comes with the `viz` extra:

```bash
pip install "jupedsim-scenarios[viz]"
```

`load_scenario` reads a scenario in format version 3: a
`scenario.json` file, a directory that holds one, or a ZIP archive
exported from the web editor. The file format is described in
[`docs/source/format.rst`](docs/source/format.rst). Scenarios of the
old format (`distributions`, `journeys_v2` and a separate `.wkt`) are
not loaded; open them in the web editor, which converts them, and
download them again.

To build a `Scenario` in pure Python — without going through a
web-app export — see
[`examples/howtos/09_build_from_scratch.ipynb`](examples/howtos/09_build_from_scratch.ipynb).

Already writing vanilla `jupedsim` code by hand? See
[`examples/howtos/12_from_vanilla_jupedsim.ipynb`](examples/howtos/12_from_vanilla_jupedsim.ipynb):
the same bottleneck study in ~45 lines of vanilla JuPedSim vs. ~20
lines here, plus a parameters × seeds sweep in one call.

### Quick script: run a ZIP and bundle the trajectory

[`examples/run_zip.py`](examples/run_zip.py) loads a scenario ZIP,
runs it, prints summary metrics (evacuation time, wall-clock time,
agent counts), and writes `<name>_run.zip` containing the original
`scenario.json` plus `trajectory.h5` — ready to
drop back into the web app for visualization.

```bash
python examples/run_zip.py my_scenario.zip [seed]
```

### Mutating a scenario — copy first, then assign

`Scenario` is a mutable object. Direct assignments and `add_*` /
`remove_*` / `set_*` calls all change the instance **in place**:

```python
base = load_scenario(...)
base.seed = 99            # this mutates `base` — every later use sees seed=99
```

That's fine when you only want one variant. For sweeps or any time
you want to keep the original intact, call `.copy()` first and edit
the clone:

```python
trial = base.copy()
trial.seed = 99
trial.max_simulation_time = 60
# base is untouched
```

`run_sweep` does this for you per trial. The pattern only matters
when you build variants manually (see
`examples/howtos/11_sweep_via_copy.ipynb`).

## Monte Carlo sweep

```python
from jupedsim_scenarios import load_scenario, run_sweep

base = load_scenario("faster_is_slower.zip")

sweep = run_sweep(
    base,
    axes={"v0": [0.8, 1.2, 1.6, 1.8]},
    apply={"v0": lambda s, v: s.set_agent_params(0, desired_speed=v)},
    seeds=range(40, 50),
    workers=4,
)

df = sweep.to_dataframe()
print(df.groupby("v0")["evacuation_time"].agg(["mean", "std"]))
sweep.cleanup()
```

`sweep.to_dataframe()` needs pandas, which comes with the `viz` extra.

`run_sweep` walks the cartesian product of `axes`, applies each axis's
mutator to an isolated `.copy()` of the base, and runs the trials.
`workers=0` uses one worker per CPU. For sweeps that need a different
scenario *shape* per trial — geometry that depends on the parameters,
routes that vary — use `run_sweep_from_factory` instead.

For a plain seed sweep, `run_local(scenario, out_dir=..., seeds=10,
workers=4)` loads the scenario, runs the seeds and writes
`scenario.json` plus `sweep.json` next to the trial trajectory files. It prints
nothing; pass `progress=` to render per-trial completion yourself.

For deeper coverage see the how-to notebooks:

- [`05_sweep_basics`](examples/howtos/05_sweep_basics.ipynb) — axes / apply / paired conditions
- [`10_sweep_save_load`](examples/howtos/10_sweep_save_load.ipynb) — `SweepResult.save` / `load`
- [`11_sweep_via_copy`](examples/howtos/11_sweep_via_copy.ipynb) — factory sweeps and `Scenario.copy()`

## Population profiles

A scenario can describe a mixed crowd. Profiles are declared once under
`agent_profiles` and referenced by share from each start area:

```json
{
  "agent_profiles": {
    "adults": {
      "desired_speed": {"distribution": "gaussian", "mean": 1.44, "std": 0.29},
      "radius": {"distribution": "constant", "mean": 0.2}
    },
    "older_adults": {
      "desired_speed": {"distribution": "gaussian", "mean": 1.04, "std": 0.27},
      "radius": {"distribution": "constant", "mean": 0.2}
    }
  },
  "start_areas": {
    "start": {
      "region": "floor",
      "boundary": [[1, 1], [4, 1], [4, 4], [1, 4]],
      "initial": {"number": 40},
      "profiles": [
        {"profile": "adults", "share": 70},
        {"profile": "older_adults", "share": 30}
      ]
    }
  }
}
```

Shares are positive numbers and relative; when the scenario runs, the
shares of a start area become whole percentages totalling 100, and a
share below 1 % is rejected. The profiles own radius and desired speed
for that area; fields a profile leaves out come from
`model.agent_defaults`. With two or more profiles, the initial agents
are assigned by largest-remainder counts shuffled with the seed, and
arrivals draw one seeded profile each. Placement spacing uses twice the
largest effective mean radius, a heuristic that does not guarantee
non-overlap. Invalid mixes raise `PopulationMixError`.

`load_population_presets()` returns five bundled presets: `general_population`
(ages 10-85), `children` (5-12), `young_people` (13-29), `adults` (30-59) and
`older_adults` (60-80), all with radius 0.2 m. `general_population` is
weighted by the RiMEA standard population (age N(50, 20) truncated to
10-85); the other bands are weighted uniformly. Desired speeds are derived from
RiMEA 4.0.0 section 3.2.2.2 Abb. 3 (after Weidmann 1992) and were **read from
a figure**. The age bands, the radius, the Gaussian shape and the derivation
method are application choices. The values were reviewed by the maintainer on 2026-11-07. Method and provenance
are in `scripts/population_presets/README.md`.

## Visualisation

Visualisation needs the optional `viz` extra (matplotlib, plotly, pandas, pedpy):

```bash
pip install "jupedsim-scenarios[viz]"
```

Two entry points cover the common cases:

```python
scenario = load_scenario("my_scenario.zip")
scenario.plot()                      # static geometry: start areas, exits, zones, waypoints

result = run_scenario(scenario, seed=42)
result.visualise()                   # interactive plotly playback of the trajectory
result.visualise(save_path="run.html")  # write a self-contained interactive page
```

`Scenario.plot()` returns a matplotlib `Axes`; pass `ax=` to draw into an
existing figure, or `show_routes=False` / `show_trajectories=` to control
overlays. A scenario of several regions gets one panel per region that is
not a connector (a landing gets its own) and a list of `Axes`; `region=` draws one region. `ScenarioResult.visualise()` returns a
`plotly.graph_objects.Figure` that renders inline in Jupyter — just make it
the last line of a cell. Frames are subsampled automatically for long runs;
override with `every_nth_frame`. It does not support scenarios of several
regions yet.

See [`02_visualisation`](examples/howtos/02_visualisation.ipynb) for a full
walkthrough.

## Analysis

Analysis is not part of this library. A run writes a JuPedSim HDF5
trajectory file; hand its content to
[PedPy](https://pedpy.readthedocs.io/) as a DataFrame:

```python
import pedpy

result = run_scenario(scenario, seed=42)
traj = pedpy.TrajectoryData(
    data=result.trajectory_dataframe(), frame_rate=result.frame_rate
)
area = pedpy.WalkableArea(result.walkable_polygon)
```

See [`run_to_pedpy`](examples/cookbook/run_to_pedpy.ipynb) for a density
profile computed this way.

## Documentation

API reference, bottleneck tutorial, and how-tos are built with Sphinx
and deployed on every push to `main` via GitHub Pages.

To build locally:

```bash
pip install -e .
pip install -r docs/requirements.txt
sphinx-build -b html docs/source docs/build/html
```

## Roadmap

Shipped: see [CHANGELOG.md](CHANGELOG.md). Current release: **0.11.0**.

On the table for future releases:

- Greenfield `Scenario()` constructor — a builder shape that doesn't
  require pre-loading a JSON template (R3.7 in
  [`docs/dev/api-design-cleanup.md`](docs/dev/api-design-cleanup.md)).
- Typed `Zone` / `Waypoint` view classes with property setters,
  replacing the `set_zone_speed_factor` / `set_waypoint_waiting_time`
  wrappers (R3.10).
- Removal of the `v0` / `v0_std` / `v0_distribution` deprecated kwargs
  (currently still accepted with `DeprecationWarning`).

Concrete proposals are tracked under
[issues](https://github.com/PedestrianDynamics/jupedsim-scenarios/issues).

## Citation

If `jupedsim-scenarios` supports work you publish, please cite the
upstream [JuPedSim](https://www.jupedsim.org/stable/citing.html)
project and link to this repository. A dedicated DOI for this
toolkit will be added once a Zenodo deposit is in place.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the dev install, local
checks, and PR conventions.

## License

MIT. See [LICENSE](LICENSE).
