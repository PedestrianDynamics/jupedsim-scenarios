# Scenario format v3, plan A: schema and single-region library

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The library reads, validates, edits, runs and saves scenario
format v3 for scenarios with one region, and no longer reads the old
format.

**Architecture:** `Scenario.raw` holds the v3 document. A validator
checks it; a translator turns it into the dictionary the existing
simulation engine (`simulation_init.py`) already consumes. The engine
itself changes in two places only: arrivals per window and the
pre-movement sampler. Native targets and several regions are plan B.

**Tech Stack:** Python 3.12, JuPedSim 2.0 (wheel from upstream CI run
`46043813480`), shapely, numpy, pytest, JSON Schema 2020-12.

**Spec:** `docs/dev/2026-11-29-scenario-format-design.md`. Read it
first; this plan argues from it.

## Scope

The spec's order of work has five steps. They become three plans, each
leaving working software:

| Plan | Spec steps | Content |
|---|---|---|
| **A (this file)** | 1, 2 | Schema, validator, v3 `Scenario`, arrivals, pre-movement, converted fixtures |
| B | 3 | Native targets, several regions, connectors, exit choice by travel time, region in the trajectory table |
| C | 4 | Web app: export v3, import old scenarios |

Plans B and C are written when A is merged, because they build on A's
interfaces. The three are released together as v3 (spec, "Order of
work"). Until B lands, a file with more than one region or with a
connector is rejected with a clear message, and an agent without a route
goes to the exit nearest by straight line.

## Global Constraints

- `format_version` is the integer `3`. Any other value is rejected with
  a message naming the version the loader reads.
- Schema `$id`: `https://www.jupedsim.org/schemas/scenario/v3.json`.
- Keys are snake_case; lengths in metres, times in seconds, speeds in
  m/s; outlines are coordinate arrays `[[x, y], ...]`.
- Ids are unique within the region namespace (floors and connectors) and
  within the target namespace (exits and waypoints).
- Unknown keys outside `editor` are an error.
- Required keys: `format_version`, `geometry` with at least one region,
  `simulation.seed`, `simulation.dt`, `simulation.max_time`,
  `model.type`, at least one start area.
- No run-time dependency is added. `jsonschema` is a **dev** dependency
  only (needs the maintainer's permission, see Task 1).
- No aliases for renamed API. No loading of the old format.
- Every commit: `ruff check src tests` and `mypy src` clean, full
  `pytest` green. Commit messages follow the repository's rules
  (imperative subject of at most 50 characters, body wrapped at 72).
- Run everything with the project venv, which must hold JuPedSim 2.0
  (Task 1, step 1). The system Python is never used.

## Review Focus

Inputs the spec implies but that are easy to leave untested:

1. **An old-format file** (no `format_version`, has `distributions`).
   Expected: one error that says the file is in the old format and that
   the web app converts it. Pinned in Task 2.
2. **An arrival window that cannot be honoured** (`number` 0, or
   `end <= start`, or two overlapping windows of one start area).
   Expected: rejected at load time with the window's path. Task 2.
3. **A density that yields no agent** (`round(density × area) == 0`).
   Expected: rejected at load time, not a run with zero agents reported
   as completed. Task 3.
4. **A start area that is full when an arrival is due.** Expected: the
   arrival is created at the next step with room, and never before its
   window starts; with `strict` the run stops with an error. Task 5.
5. **An area that lies outside its region**, or only partly inside.
   Expected: fully outside is an error; partly inside is accepted and
   clipped, as the spec says. Task 2.

---

## File structure

| File | Responsibility |
|---|---|
| `src/jupedsim_scenarios/schema/scenario-v3.json` (new) | The JSON Schema, shipped as package data |
| `src/jupedsim_scenarios/format_v3.py` (new) | `validate()`, `ScenarioFormatError`, cross-reference checks |
| `src/jupedsim_scenarios/engine_input.py` (new) | Translate a valid v3 document into the engine's dictionary |
| `src/jupedsim_scenarios/premovement.py` (new) | Pre-movement distributions and sampler |
| `src/jupedsim_scenarios/runner.py` | `Scenario` on v3, `load_scenario`, `save_scenario` |
| `src/jupedsim_scenarios/simulation_init.py` | Arrivals per window; use `premovement.py` |
| `scripts/convert_legacy_scenario.py` (new) | Dev tool: old file to v3, with a list of approximations |
| `tests/format/valid/*.json`, `tests/format/invalid/*.json` (new) | Acceptance scenarios and deliberately broken files |
| `docs/source/format.rst` (new) | Reference page |

`runner.py` is 2,469 lines. This plan does not split it; it replaces the
bodies of `Scenario`'s methods in place.

---

### Task 1: Schema and acceptance files

**Files:**
- Create: `src/jupedsim_scenarios/schema/scenario-v3.json`
- Create: `tests/format/valid/staircase.json`, `tests/format/valid/two_windows.json`, `tests/format/valid/waiting_corridor.json`
- Create: `tests/format/invalid/<case>.json` (one per row of the table below)
- Create: `tests/test_format_schema.py`
- Modify: `pyproject.toml` (dev extra, package data)

**Interfaces:**
- Produces: the schema file at
  `importlib.resources.files("jupedsim_scenarios") / "schema" / "scenario-v3.json"`;
  the fixture directories; `tests/format/invalid/` file names used by
  Task 2.

- [ ] **Step 1: Put JuPedSim 2.0 into the project venv**

```bash
gh run download 46043813480 --repo PedestrianDynamics/jupedsim \
  --name python-packages-<os>-<arch>-cp312 --dir /tmp/jps2-wheel
.venv/bin/pip install /tmp/jps2-wheel/*.whl && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -c "import jupedsim; print(jupedsim.__version__)"
```
Expected: `2.0.0`. If the venv is Python 3.11, recreate it with 3.12.

- [ ] **Step 2: Ask the maintainer to allow `jsonschema` as a dev dependency**, then add `"jsonschema>=4.20"` to the `dev` extra and the schema directory to the package data.

- [ ] **Step 3: Write the three valid files.** `staircase.json` is the
  spec's reference example verbatim. `two_windows.json`: one region
  `[[0,0],[20,0],[20,5],[0,5]]`, one start area with no `initial` and
  `arrivals` `[{"start":0,"end":5,"number":5},{"start":65,"end":70,"number":5}]`,
  one exit, `max_time` 200. `waiting_corridor.json`: the same corridor,
  `initial.number` 10, a waypoint with
  `waiting_time {"distribution":"constant","mean":5.0}` and a route
  `[waypoint, exit]`.

- [ ] **Step 4: Write the invalid files**

| File | Defect |
|---|---|
| `old_format.json` | no `format_version`, has `distributions` |
| `wrong_version.json` | `format_version: 2` |
| `unknown_key.json` | `simulation.max_tme` |
| `missing_dt.json` | no `simulation.dt` |
| `no_start_area.json` | `start_areas: {}` |
| `start_area_empty.json` | neither `initial` nor `arrivals` |
| `target_id_clash.json` | `exits.main` and `waypoints.main` |
| `region_id_clash.json` | a floor and a connector both `a` |
| `dangling_route_target.json` | route names `nowhere` |
| `dangling_region.json` | exit area in region `cellar` |
| `area_outside_region.json` | exit area fully outside its region |
| `wait_and_throughput.json` | waypoint with both behaviours |
| `window_reversed.json` | `end <= start` |
| `window_zero.json` | `number: 0` |
| `windows_overlap.json` | two windows of one start area overlap |

- [ ] **Step 5: Write the failing tests**

```python
VALID = sorted((FORMAT_DIR / "valid").glob("*.json"))
SCHEMA_INVALID = ["wrong_version", "unknown_key", "missing_dt",
                  "no_start_area", "start_area_empty", "wait_and_throughput",
                  "window_zero", "old_format"]

@pytest.mark.parametrize("path", VALID, ids=lambda p: p.stem)
def test_valid_files_match_the_schema(path):
    jsonschema.Draft202012Validator(load_schema()).validate(json.loads(path.read_text()))

@pytest.mark.parametrize("name", SCHEMA_INVALID)
def test_schema_rejects(name):
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(load_schema()).validate(read_invalid(name))

def test_schema_id():
    assert load_schema()["$id"] == "https://www.jupedsim.org/schemas/scenario/v3.json"
```

- [ ] **Step 6: Run** `.venv/bin/python -m pytest tests/test_format_schema.py -o addopts=""` and see it fail (no schema file).

- [ ] **Step 7: Write `scenario-v3.json`** (draft 2020-12) from the spec's
  section "The format". `additionalProperties: false` everywhere except
  `editor`. `initial` is `oneOf` number / density. A waypoint uses
  `not: {required: [waiting_time, max_throughput]}`. A start area uses
  `anyOf: [{required: [initial]}, {required: [arrivals]}]`.
  `model.type` is an `enum` of the seven class names in the spec.

- [ ] **Step 8: Run the tests**, expect all green.

- [ ] **Step 9: Commit** `Add the scenario format v3 schema`.

---

### Task 2: Validator

**Files:**
- Create: `src/jupedsim_scenarios/format_v3.py`
- Test: `tests/test_format_validate.py`

**Interfaces:**
- Produces:
  - `class ScenarioFormatError(ValueError)` with attribute `path: str`
    (dotted, e.g. `start_areas.office.initial.number`); `str(error)`
    starts with the path.
  - `validate(data: dict) -> None`
  - `FORMAT_VERSION = 3`

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("path", VALID, ids=lambda p: p.stem)
def test_valid_files_pass(path):
    validate(json.loads(path.read_text()))

EXPECTED_PATH = {
    "wrong_version": "format_version",
    "unknown_key": "simulation.max_tme",
    "missing_dt": "simulation.dt",
    "no_start_area": "start_areas",
    "start_area_empty": "start_areas.hall",
    "target_id_clash": "waypoints.main",
    "region_id_clash": "geometry.connectors.a",
    "dangling_route_target": "routes.r.targets[1]",
    "dangling_region": "exits.main.areas[0].region",
    "area_outside_region": "exits.main.areas[0].boundary",
    "wait_and_throughput": "waypoints.desk",
    "window_reversed": "start_areas.hall.arrivals[0]",
    "window_zero": "start_areas.hall.arrivals[0].number",
    "windows_overlap": "start_areas.hall.arrivals[1]",
}

@pytest.mark.parametrize("name,path", EXPECTED_PATH.items())
def test_invalid_files_fail_at_the_right_place(name, path):
    with pytest.raises(ScenarioFormatError) as excinfo:
        validate(read_invalid(name))
    assert excinfo.value.path == path

def test_old_format_is_named_as_such():
    with pytest.raises(ScenarioFormatError, match="old scenario format.*web app"):
        validate(read_invalid("old_format"))

def test_wrong_version_names_the_supported_one():
    with pytest.raises(ScenarioFormatError, match="reads version 3"):
        validate(read_invalid("wrong_version"))

def test_area_partly_inside_its_region_is_accepted():
    data = read_valid("waiting_corridor")
    data["exits"]["main"]["areas"][0]["boundary"] = [[19, 2], [21, 2], [21, 3], [19, 3]]
    validate(data)

def test_schema_and_validator_agree_on_every_fixture():
    # every file under tests/format: schema verdict == validator verdict,
    # except the cross-reference cases the schema cannot express
```

- [ ] **Step 2: Run, see them fail.**

- [ ] **Step 3: Implement `validate`.** Hand-written checks, no
  `jsonschema` import. Order: old-format detection, version, required
  keys and unknown keys per section, value ranges, id namespaces,
  references (`region`, `route`, `profile`, route targets), geometry
  (areas valid polygons without holes, intersecting their region;
  windows half-open, positive, non-overlapping per start area).

- [ ] **Step 4: Run** the file's tests and the full suite; expect green.

- [ ] **Step 5: Commit** `Validate scenario format v3 documents`.

---

### Task 3: Translate v3 into the engine's input

**Files:**
- Create: `src/jupedsim_scenarios/engine_input.py`
- Test: `tests/test_engine_input.py`

**Interfaces:**
- Consumes: `validate` (Task 2).
- Produces: `to_engine_input(data: dict) -> tuple[dict, str]`, returning
  the dictionary `initialize_simulation_from_json` consumes today and
  the walkable area as WKT. Raises
  `ScenarioFormatError(path="geometry")` with the text
  `several regions and connectors need plan B` for more than one region
  or any connector.

Mapping decisions the implementer cannot infer:

| v3 | Engine dictionary |
|---|---|
| region `boundary` + `holes` | walkable WKT polygon |
| `start_areas.<id>` | `distributions.<id>` with `parameters` |
| `initial.number` | `number`, `distribution_mode: "by_number"` |
| `initial.density` | `number = round(density × area)` (Python `round`, ties to even), area = start polygon ∩ region; `0` is a `ScenarioFormatError` at `start_areas.<id>.initial.density` |
| `arrivals` | `use_flow_spawning: true`, `flow_schedule` (keys `flow_start_time`, `flow_end_time`, `number`), `initial_number` from `initial` |
| `premovement` | `use_premovement`, `premovement_distribution`, `premovement_param_a`, `premovement_param_b`, `premovement_seed` |
| `waypoints.<id>` named by some route | `checkpoints.<id>` |
| `waypoints.<id>` named by no route | dropped (spec: unused unless a route names it) |
| target `areas` | one area: its `coordinates`. Several areas whose union is one polygon: the union. Several separate areas: `ScenarioFormatError` at the target's path naming plan B |
| `routes` + start area `routes` | `journeys_v2` (`sequence`) + `journey_weights` |
| `agent_profiles` + start area `profiles` | `population_profiles` + the area's mix (see `population.py`) |
| `model.type` | the engine's model name (inverse of `_MODEL_BUILDERS`) |
| `model.parameters`, `model.agent_defaults` | prefixed keys in `simulationParams` (inverse of `_MODEL_PARAM_KEYS` / `PER_AGENT_FIELDS`) |
| zone without `boundary` | zone polygon = the region's boundary |
| `editor` | not passed on |

- [ ] **Step 1: Write the failing tests**

```python
def test_density_rounds_ties_to_even():
    data = corridor(initial={"density": 0.025})      # 20 m x 5 m start area = 100 m2 -> 2.5
    engine, _ = to_engine_input(data)
    assert engine["distributions"]["hall"]["parameters"]["number"] == 2

def test_density_without_agents_is_rejected():
    with pytest.raises(ScenarioFormatError) as excinfo:
        to_engine_input(corridor(initial={"density": 0.001}))
    assert excinfo.value.path == "start_areas.hall.initial.density"

def test_unreferenced_waypoint_is_dropped():
    data = read_valid("waiting_corridor"); data["routes"] = {}
    data["start_areas"]["hall"].pop("routes")
    engine, _ = to_engine_input(data)
    assert engine["checkpoints"] == {}

def test_arrivals_become_a_schedule_and_initial_stays_separate():
    engine, _ = to_engine_input(read_valid("two_windows"))
    p = engine["distributions"]["source"]["parameters"]
    assert [w["number"] for w in p["flow_schedule"]] == [5, 5]
    assert p.get("initial_number", 0) == 0

def test_several_regions_point_to_plan_b():
    with pytest.raises(ScenarioFormatError, match="plan B"):
        to_engine_input(read_valid("staircase"))

def test_model_parameters_get_their_engine_names():
    data = corridor(model={"type": "GeneralizedCentrifugalForceModel",
                           "parameters": {"strength_neighbor_repulsion": 0.4}})
    engine, _ = to_engine_input(data)
    sim = engine["config"]["simulation_settings"]["simulationParams"]
    assert sim["gcfm_strength_neighbor_repulsion"] == 0.4
    assert sim["model_type"] == "GeneralizedCentrifugalForceModel"
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement `to_engine_input`** as one small function per
  row group of the table.
- [ ] **Step 4: Run; expect green.**
- [ ] **Step 5: Commit** `Translate format v3 into the engine's input`.

---

### Task 4: Pre-movement sampler in the library

**Files:**
- Create: `src/jupedsim_scenarios/premovement.py`
- Modify: `src/jupedsim_scenarios/simulation_init.py` (the two lazy
  `from utils.premovement_distributions import ...` sites)
- Test: `tests/test_premovement.py`

**Interfaces:**
- Produces: `sample_premovement(distribution: str, a: float, b: float, n: int, seed: int) -> list[float]`
  for `gamma`, `lognormal`, `weibull`, `uniform`. Unknown name raises
  `ValueError`. No presets: the file always carries `a` and `b`.

The reference implementation is the web app's
`backend/utils/premovement_distributions.py` (148 lines). Port the four
distributions with identical parameterisation and random-number calls,
so a seed gives the same times in app and library.

- [ ] **Step 1: Write the failing tests**

```python
def test_same_seed_same_times():
    assert sample_premovement("gamma", 2.0, 15.0, 5, 7) == sample_premovement("gamma", 2.0, 15.0, 5, 7)

@pytest.mark.parametrize("name", ["gamma", "lognormal", "weibull", "uniform"])
def test_times_are_non_negative(name):
    assert min(sample_premovement(name, 2.0, 15.0, 200, 1)) >= 0.0

def test_unknown_distribution():
    with pytest.raises(ValueError, match="premovement distribution"):
        sample_premovement("cauchy", 1.0, 1.0, 1, 1)

def test_run_with_premovement_needs_no_app_module(corridor_v3):
    corridor_v3.raw["start_areas"]["hall"]["premovement"] = {"distribution": "gamma", "a": 2.0, "b": 5.0}
    result = run_scenario(corridor_v3, seed=1)   # fails today with ModuleNotFoundError: utils
    assert result.success
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement** the module and replace both import sites.
  The fourth test passes only after Task 6; mark it
  `xfail(strict=True)` here and remove the mark in Task 6.
- [ ] **Step 4: Record** five reference values per distribution from the
  app's module (run it once with seed 7) and assert them, so the port is
  proven identical.
- [ ] **Step 5: Run; commit** `Move the pre-movement sampler into the library`.

---

### Task 5: Arrivals per window

**Files:**
- Modify: `src/jupedsim_scenarios/simulation_init.py` (flow set-up,
  around `flow_rate = n_agents / flow_duration`)
- Modify: `src/jupedsim_scenarios/runner.py` (`_spawn_flow_agents`,
  `_try_spawn_one_flow_agent`)
- Test: `tests/test_arrival_windows.py`

**Interfaces:**
- Produces: `arrival_times(windows: list[dict]) -> list[float]` in
  `simulation_init.py`: for each window `start + k * (end - start) / number`
  for `k = 0 .. number - 1`, all windows merged and sorted. The runner
  creates one agent per due time.

Rule: an agent is created at the first step whose time is `>=` its due
time and at which the start area has room. With `strict` on the window,
no room at the due time stops the run with the existing strict-spawning
error.

- [ ] **Step 1: Write the failing tests**

```python
def test_arrival_times_are_half_open_and_evenly_spaced():
    windows = [{"flow_start_time": 0, "flow_end_time": 5, "number": 5},
               {"flow_start_time": 65, "flow_end_time": 70, "number": 5}]
    assert arrival_times(windows) == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]

def test_no_arrival_between_two_windows(two_windows_scenario):
    result = run_scenario(two_windows_scenario, seed=1)
    try:
        frames = result.trajectory_dataframe().groupby("id").frame.min()
        created = sorted((frames / result.frame_rate).round(1))
        assert created == [0, 1, 2, 3, 4, 65, 66, 67, 68, 69]
        assert result.total_agents == 10
    finally:
        result.cleanup()

def test_blocked_arrival_waits_and_never_comes_early(...):
    # start area that holds one agent, exit closed by max_time: every
    # creation time >= its due time, creation times strictly increasing

def test_initial_and_arrivals_add_up(...):
    # initial 3 + windows 2 + 2 -> total_agents == 7, three agents in frame 0
```

On `main` the second test gives one arrival every 7 s (0, 7.1, ...,
63.1).

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Replace the single frequency per source by
  the list of due times; keep the per-arrival profile draw
  (`sample_flow_arrival`) and its random stream unchanged.
- [ ] **Step 4: Run the full suite.** The golden fixture
  `flow_near_capacity` will change its hash, because the first arrival
  now comes at the window start. Re-record that one entry with
  `scripts/golden_record.py` and say so in the commit body. No other
  golden entry may change.
- [ ] **Step 5: Commit** `Create arrivals per window, not across them`.

---

### Task 6: `Scenario` on format v3

**Files:**
- Modify: `src/jupedsim_scenarios/runner.py` (`Scenario`,
  `load_scenario`, `save_scenario`, the three `_load_scenario_from_*`)
- Modify: `src/jupedsim_scenarios/sweep.py`, `local.py`, `__init__.py`
- Modify: `tests/conftest.py` (fixture `corridor_scenario` on v3; add
  `corridor_v3`, `two_windows_scenario`)
- Test: `tests/test_scenario_v3.py`; adapt the existing `Scenario` tests

**Interfaces:**
- Consumes: `validate`, `to_engine_input`.
- Produces (replacing the old names, no aliases):

| Old | New |
|---|---|
| `Scenario.distributions` | `Scenario.start_areas` |
| `add_distribution`, `remove_distribution`, `list_distributions` | `add_start_area`, `remove_start_area`, `list_start_areas` |
| `set_agent_count(id, n)` | `set_initial_count(id, n)` |
| `set_flow_schedule(id, schedule, keep_initial_agents=)` | `set_arrivals(id, windows)` with windows `{"start", "end", "number"}`; `initial` is left untouched |
| `walkable_area_wkt` field | `Scenario.regions` (read-only view of `geometry.regions`) and `walkable_polygon` (the single region, error if several) |
| `model_type`, `sim_params`, `seed`, `max_simulation_time` | unchanged names, backed by `raw["model"]` / `raw["simulation"]` |
| `load_scenario(path)` | reads `scenario.json`, a directory holding it, or a zip holding it; validates |
| `save_scenario(scenario, path)` | writes `scenario.json`; `editor` is written back unchanged |

  `Scenario.waypoints`, `routes`, `zones`, `exits`, `add_waypoint`,
  `add_exit`, `add_zone`, `set_zone_speed_factor`,
  `set_waypoint_waiting_time`, `set_agent_params`, `set_model_params`,
  `scale_agents`, `copy`, `plot`, `summary` keep their names and now
  read and write v3 keys. `add_exit` / `add_waypoint` take
  `coordinates` and an optional `region` (default: the only region).

- [ ] **Step 1: Write the failing tests**

```python
def test_load_validate_roundtrip(tmp_path):
    scenario = load_scenario(VALID_DIR / "waiting_corridor.json")
    save_scenario(scenario, tmp_path / "scenario.json")
    assert json.loads((tmp_path / "scenario.json").read_text()) == scenario.raw

def test_editor_section_survives_a_roundtrip(tmp_path): ...
def test_loading_an_old_file_names_the_app_importer(): ...   # ScenarioFormatError, "web app"

def test_setters_keep_the_document_valid(corridor_v3):
    corridor_v3.set_initial_count("hall", 25)
    corridor_v3.set_arrivals("hall", [{"start": 0, "end": 10, "number": 5}])
    corridor_v3.set_waypoint_waiting_time("desk", 8.0)
    validate(corridor_v3.raw)
    assert corridor_v3.raw["start_areas"]["hall"]["initial"] == {"number": 25}

def test_set_arrivals_keeps_the_initial_population(corridor_v3): ...
def test_add_start_area_defaults_to_the_only_region(corridor_v3): ...
def test_waiting_corridor_agents_wait(...):
    # every agent stays inside the waypoint polygon for at least 5 s
def test_summary_names_start_areas_and_routes(...): ...
```

- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** `run_scenario` / `ScenarioRunner` call
  `validate(scenario.raw)` then `to_engine_input(scenario.raw)`. Every
  setter validates its own arguments as today and edits the v3 keys.
- [ ] **Step 4: Adapt the existing tests** to the new names and to v3
  fixtures (Task 7 supplies the converted files; do the two tasks on one
  branch and commit them together if the suite cannot be green in
  between).
- [ ] **Step 5: Remove the `xfail`** from Task 4's fourth test.
- [ ] **Step 6: Run the full suite, ruff, mypy. Commit**
  `Read and write scenario format v3 in Scenario`.

---

### Task 7: Convert fixtures, examples and docs

**Files:**
- Create: `scripts/convert_legacy_scenario.py`
- Convert: `tests/fixtures/*`, `tests/golden/fixtures/*`,
  `examples/assets/*`, `examples/cookbook/scenario_files/*`
- Modify: every notebook under `examples/`, `README.md`,
  `docs/source/*.rst`, `CHANGELOG.md`
- Create: `docs/source/format.rst`
- Test: `tests/test_convert_legacy.py`

**Interfaces:**
- Produces: `convert(old: dict, walkable_wkt: str) -> tuple[dict, list[str]]`
  returning the v3 document and a list of human-readable notes for
  everything that is not carried over faithfully. This is a development
  tool, not part of the package; plan C reuses its rules for the app's
  importer.

The rules are the spec's section "What the app's importer must
preserve", items 1 to 6. In particular: write the implied route of a
file without routes; note as approximate any exit choice that depended
on spawn position; turn `percentage` into an explicit count, into
`arrivals` if the source used flow spawning and into `initial.number`
otherwise; note every old multi-window schedule.

- [ ] **Step 1: Write the failing tests**

```python
def test_implied_wait_becomes_an_explicit_route():
    v3, notes = convert(*read_old("waiting-stage-corridor"))
    route = next(iter(v3["routes"].values()))
    assert route["targets"] == ["jps-checkpoints_0", "jps-exits_0"]

def test_percentage_with_flow_goes_to_arrivals(): ...
def test_percentage_without_flow_goes_to_initial(): ...
def test_multi_window_schedule_is_noted(): ...       # "arrival windows" in a note
def test_spawn_dependent_exit_choice_is_noted_as_approximate(): ...
def test_converted_files_validate(): ...             # every converted fixture passes validate()
```

- [ ] **Step 2: Run, see them fail. Step 3: Implement.**
- [ ] **Step 4: Convert all fixtures and assets** with the script and
  commit the notes it prints for each file in the commit body.
- [ ] **Step 5: Golden runs.** Run `tests/test_golden_run.py`. The seven
  non-flow fixtures must keep their hashes: the conversion changed the
  file format, not the run. A changed hash is a bug in Task 3 or in the
  converter; fix it, do not re-record.
- [ ] **Step 6: Notebooks and docs.** Rename API calls, replace
  `raw["journeys_v2"]` edits by `raw["routes"]`, write `format.rst` from
  the spec (one section per top-level key, the reference example, the
  list of required keys and defaults), link it from `index.rst` and
  `concepts.rst`. Execute all notebooks:
  `.venv/bin/python -m pytest -o addopts="" --nbmake --nbmake-timeout=1500 $(git ls-files 'examples/*.ipynb' 'examples/**/*.ipynb')`.
  Build the docs: `sphinx-build -b html docs/source /tmp/docs-v3`.
- [ ] **Step 7: Changelog** under `[Unreleased]`: the new format, the
  renamed API, the removed old-format loader, the arrivals fix, the
  pre-movement fix.
- [ ] **Step 8: Commit** `Convert fixtures, examples and docs to format v3`.

---

## Done when

- `validate()` accepts the three acceptance files and rejects every file
  under `tests/format/invalid/` at the expected path.
- Acceptance scenario 2 (two windows) creates agents at 0, 1, 2, 3, 4 s
  and 65, 66, 67, 68, 69 s.
- The waiting corridor's agents each wait at least 5 s at the waypoint.
- `staircase.json` validates and is rejected at run time with the
  message that names plan B.
- Seven of eight golden hashes are unchanged; the flow fixture is
  re-recorded once, with the reason in its commit.
- ruff, mypy, the full test suite, all notebooks and the docs build
  pass on JuPedSim 2.0.
