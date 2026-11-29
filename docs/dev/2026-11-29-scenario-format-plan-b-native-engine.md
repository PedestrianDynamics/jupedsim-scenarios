# Scenario format v3, plan B: native engine and several regions

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The library runs every scenario the format v3 describes:
several regions and connectors, targets with several areas, exit choice
by travel time, closed routes and scenarios without an exit, with region
and `z` in the trajectory table.

**Architecture:** A new engine reads the v3 document directly. It builds
the JuPedSim geometry, registers every exit and waypoint as a native
target and moves agents with native routes. The library keeps only what
JuPedSim does not offer: waiting, throughput limits, speed zones,
pre-movement, arrivals and the choice of a route. The old engine
(`engine_input.py`, `simulation_init.py`, `direct_steering_runtime.py`)
stays until the new one passes all v3 fixtures, then it is removed.

**Tech Stack:** Python 3.12, JuPedSim 2.0 (wheel from upstream CI run
`46043813480`), shapely, numpy, h5py (already a dependency of JuPedSim's
HDF5 writer; check before importing it directly), pytest.

**Spec:** `docs/dev/2026-11-29-scenario-format-design.md`. Read
"Targets", "Routes", "Geometry", "Output" and "Order of work" step 3
first; this plan argues from them. `docs/source/format.rst`, section
"What runs today", lists what this plan has to lift.

**Decided by the maintainer (2026-11-29):** approach A, a new engine on
native targets, not an extension of the old one.

## What the spike established

Run on JuPedSim 2.0.0 before this plan was written. An implementer can
rely on these; anything else about the API is checked against the
installed package, not guessed.

- `GeometryBuilder.add_region(boundary=, holes=, height=, name=)` and
  `connect_regions(from_region=, from_edge=, to_region=, to_edge=,
  name=)`; `height` is required. After `build()`, region handles are
  fetched again with `geometry.region(name)`.
- `sim.add_target(jps.Exit([(polygon, region), ...]))`,
  `jps.Waypoint(...)` likewise; areas may lie in different regions and
  the agent takes the one with the lower travel time.
- `sim.add_route([jps.FixedTransition(jps.AGENT_LOCATION, target)])`.
  A target with two outgoing transitions in one route is rejected, so
  "A, B, A, exit" cannot be one native route.
- `sim.travel_time(target, location)`: target first. It is the walking
  time at 1 m/s. The first call per target solves its floor field (about
  1.6 ms on a 60 m x 30 m floor); `build()` rejects disconnected
  regions, so no reachable-or-not case arises inside one geometry.
- `sim.reached_targets()` holds the arrivals of the last `iterate()`
  only (`.agent_id`, `.target`, `.time`, `.location`). Arrival at a
  waypoint fires at its edge (0.00 to 0.01 m inside).
- An agent that reaches a native `Exit` is removed at once;
  `removed_agents()` records the exit. `mark_agent_for_removal` loses
  the exit name.
- `agent.reroute(route=...)`, `agent.reroute(steer_to=location)`;
  `agent.location.region_id`, `.z`; `sim.agents_in_polygon(polygon,
  region=)` works per region and raises if the polygon misses it.
- `Hdf5TrajectoryWriter` writes `frame, id, x, y, z, region_id` for all
  regions. The library's reader takes region 0 only and drops `z`: on
  the staircase that is 19 % of the rows.
- Agent ids and target ids count per process, not per simulation, and a
  rejected `add_agent` uses up an id.
- `add_agent` on a taken spot raises `SimulationError` with "too close
  to" in the message (agent or geometry boundary).
- 500 agents on one floor: 0.45 ms per step with a native route against
  3.37 ms for the old engine's steering plus its Python reach checks.
- A lone agent exactly on a line of symmetry in front of a wall can
  stand still for ever (JuPedSim behaviour; reproduction in
  `~/workspace/playground/jupedsim-symmetry-deadlock/repro.py`). Tests
  must not place a single agent on such a line.

## Design

### One native route per target

The engine registers one route per target: "from wherever you are, go to
T". An agent carries its list of targets (its v3 route) and an index.
When JuPedSim reports that the agent reached target `i`, the engine
applies that target's behaviour (wait, gate) and then reroutes the agent
to the route of target `i + 1`. This costs one `reroute` per arrival and
gives, with one mechanism:

- the same target twice in a route ("A, B, A, exit");
- closed routes: after the last target the index wraps to 0 when the
  last target is not an exit, and the run ends at `max_time`;
- waits and gates, which need the engine at every arrival anyway.

An agent whose start area lists no route gets a one-target list: the
exit with the lowest `travel_time` from where it is created. A scenario
without exits and without routes leaves such an agent standing; the
validator rejects a start area that has no route when the scenario has
no exit.

### Behaviours

| Behaviour | Mechanism |
|---|---|
| Waiting at a waypoint | On arrival the agent is sent to a seeded random point inside the area it entered (`reroute(steer_to=)`), so it does not block the entrance. The wait starts at arrival and lasts the sampled time; then the agent is rerouted to its next target. |
| Throughput limit | A limited exit gets a gate: a waypoint over the same areas. Agents bound for the exit are routed to the gate, queue first-in-first-out, stand where they arrived (`steer_to` their own location) and are released to the exit one every `1 / max_throughput` seconds. A limited waypoint is its own gate: release sends the agent to its next target. |
| Speed zone | Each step, agents inside the zone's polygon in the zone's region get `desired_speed = own speed x factor`; on leaving, their own speed is restored. With several zones the factor furthest from 1 wins, as today. A zone without boundary covers its region; on a connector the test is the agent's region id. |
| Pre-movement | The agent is created with desired speed 0 and gets its own speed when its time has passed. An arrival's clock starts at creation. The engine keeps one "own speed" per agent that zones and pre-movement both read. |
| Arrivals | Due times per window, at most one per start area and step, backlog in due order, `strict` per window: the rules of plan A, unchanged. |
| Route choice | Drawn by weight from a seeded generator when the agent is created. |

### Identity and reproducibility

Every agent gets a run-local id: 1, 2, 3, ... in order of creation. The
engine keeps the map to JuPedSim's id. Seeds, results, error messages
and the trajectory table use the run-local id only, so the same scenario
and seed give the same table in a fresh process and in a reused one.

### Output

`trajectory_dataframe()` returns `frame, id, x, y, z, region` for all
regions, with `id` the run-local id and `region` the v3 region id.
Single-region scenarios get the two extra columns too.

## Global Constraints

- The format, schema `$id` and validator rules of plan A stand. This
  plan changes the validator only where a rule depended on what the old
  engine could run.
- User-facing ids are v3 ids; agent ids are run-local.
- Same scenario, same seed, same JuPedSim build: same trajectory table,
  also for the second run in one process and under `run_sweep` with any
  number of workers.
- No run-time dependency is added without asking the maintainer.
- A set-up error stops the run with a message that names the element by
  its v3 id. Nothing is skipped silently.
- The old engine is not changed in this plan except to be removed. Until
  Task 7 the default engine is the old one, so `main` stays releasable
  after every task.
- Golden entries are re-recorded once, in Task 7, with the comparison
  table of Task 7 in the commit body. Never before.
- The public names `sample_flow_arrival` and
  `sample_flow_arrival_with_profile` keep working.
- The web app still pins an older release and calls the old engine's
  entry point; it is ported in plan C. Removing the old engine here is
  safe for the app only because of that pin; say so in the changelog.

## Review Focus

1. A waiting waypoint with more agents than it has room for: later
   agents must still be counted as arrived and wait their time, not
   circle outside for ever.
2. A gate with agents arriving faster than it releases, next to a second
   unlimited exit: agents already queued stay queued (no re-choice), and
   release order is arrival order.
3. An agent in a zone when its pre-movement ends, and an agent whose
   wait ends inside a zone: the speed after the event is own speed times
   the zone factor, not own speed.
4. Two stacked floors with a zone on one: agents on the other floor at
   the same x, y keep their speed.
5. A run that ends at `max_time` with agents waiting, queued or not yet
   created: status `timeout`, `success` false, the counts add up to the
   declared total.

---

### Task 1: Geometry from the document

**Files:**
- Create: `src/jupedsim_scenarios/geometry.py`
- Modify: `src/jupedsim_scenarios/format_v3.py`
- Test: `tests/test_geometry_v3.py`

**Interfaces:**
- Produces: `build_geometry(data: dict) -> BuiltGeometry` with
  `.geometry` (JuPedSim geometry), `.regions: dict[str, Region]` (floors
  and connectors by v3 id, handles valid after build),
  `.region_ids: dict[int, str]` (JuPedSim region id to v3 id),
  `.polygon(region_id: str) -> shapely Polygon` (for a connector: its
  horizontal projection).
- Produces: `area_of(data, region_id, boundary) -> float`, the walkable
  area of a polygon in a region, used for densities.

- [ ] **Step 1: Failing tests.** `staircase.json` builds five regions
  with the heights of the file; a connector whose edge is not an edge of
  its region raises `ScenarioFormatError` at
  `geometry.connectors.<id>` carrying JuPedSim's message; a density of
  1.0 on a start area covering a whole stair gives the count for its
  projected area; `waiting_corridor.json` builds one region with its
  hole.
- [ ] **Step 2: Implement.** The validator now checks an area on a
  connector against the connector's projection, the way it checks floor
  areas (overlap, not containment: the format page says so).
- [ ] **Step 3: Commit** `Build the geometry from a v3 document`.

### Task 2: Engine core

**Files:**
- Create: `src/jupedsim_scenarios/engine.py`
- Modify: `src/jupedsim_scenarios/runner.py` (`ScenarioRunner`,
  `ScenarioResult`, trajectory reading)
- Test: `tests/test_engine_core.py`

**Interfaces:**
- Consumes: `build_geometry`, `validate`, `population.resolve_groups`,
  `create_agent_state` and the sampling helpers of the old engine by
  import (they move in Task 8).
- Produces: `class Engine` with `Engine(data: dict, *, seed: int | None,
  dt: float | None, writer)`, `step() -> None`, `time`, `finished`,
  `counts() -> dict` (declared, created, evacuated, remaining,
  arrivals_not_created). `ScenarioRunner(scenario, engine="old" |
  "native")`, default `"old"`; `run_scenario(..., engine=)` likewise.
  The argument exists only until Task 7.
- Produces: `ScenarioResult.trajectory_dataframe()` with columns
  `frame, id, x, y, z, region` on the native engine.

Scope: initial population only, constant or sampled profiles, routes
without behaviour, no-route exit choice by travel time, run to the last
agent or `max_time`. No waits, gates, zones, pre-movement or arrivals
yet; a document that uses one raises `NotImplementedError` naming it,
until its task lands.

- [ ] **Step 1: Failing tests.**
  - `staircase.json` runs on the native engine; every agent's sequence
    of regions is `upper, stair_upper, landing, stair_lower, ground`;
    `z` falls from 3.0 to 0.
  - A floor with a wall in front of the straight-line-nearest exit:
    agents without a route leave through the exit with the lower travel
    time (build the document in the test; keep agents off the wall's
    line of symmetry).
  - A route `[w1, w2, main]` is followed in order (first frame inside
    each area increases along the route).
  - The same document run twice in one process, and after another
    scenario ran in between, gives identical tables; ids are 1..N.
  - An exit with two areas on different floors: each agent leaves
    through the area on its own floor.
- [ ] **Step 2: Implement** the per-target routes, the arrival loop on
  `reached_targets()` and `removed_agents()`, run-local ids, and the
  trajectory reader for all regions.
- [ ] **Step 3: Commit** `Add an engine on native targets`.

### Task 3: Waiting and throughput limits

**Files:** `src/jupedsim_scenarios/engine.py`, `behaviours.py` (create,
if `engine.py` would pass about 400 lines), `tests/test_engine_holds.py`

- [ ] **Step 1: Failing tests.**
  - Waiting corridor on the native engine: every agent is inside the
    waypoint for at least 5 s; with a gaussian wait and a fixed seed the
    waits are the sampled ones.
  - Review Focus 1: 30 agents, a waypoint of 2 m x 2 m, wait 5 s: all 30
    arrive, wait and leave before `max_time`.
  - An exit limited to 0.5 agents/s with 10 agents: gaps between
    removals are 2.0 s within two steps; the result names the exit.
  - Review Focus 2.
  - A waypoint limited to 1 agent/s: gaps between departures to the next
    target are 1.0 s within two steps.
  - A route `[desk, w2, desk, main]` with a wait at `desk`: every agent
    waits twice.
- [ ] **Step 2: Implement.** Wait times are sampled per agent and visit
  from a stream seeded by scenario seed, run-local id and visit number.
- [ ] **Step 3: Commit** `Hold agents at waypoints and gates`.

### Task 4: Zones and pre-movement

**Files:** `src/jupedsim_scenarios/engine.py` or `behaviours.py`,
`tests/test_engine_speed.py`

- [ ] **Step 1: Failing tests.** A zone of factor 0.5 over a corridor
  section: mean speed inside is half the speed outside within 10 %;
  speed is restored after the zone. Review Focus 3 and 4. A zone on
  `stair_lower` of the staircase slows agents there only. Pre-movement
  uniform 10 to 12 s: no agent moves more than 0.3 m before 10 s.
- [ ] **Step 2: Implement** with one "own speed" per agent.
- [ ] **Step 3: Commit** `Apply speed zones and pre-movement`.

### Task 5: Arrivals, profiles and route weights

**Files:** `src/jupedsim_scenarios/engine.py`, `arrivals.py` (create:
the due-time and backlog logic, moved out of `simulation_init.py` and
`runner.py` by copy; the old engine keeps its own until Task 8),
`tests/test_engine_arrivals.py`

- [ ] **Step 1: Failing tests.** Port every case of
  `tests/test_arrival_windows.py` to the native engine (creation times
  0 to 4 s and 65 to 69 s, initial plus arrivals, blocked arrival never
  early, strict fails at its due time also behind a backlog, strict
  spacing below `dt` rejected at set-up, arrivals outstanding at
  `max_time` give `timeout`). Two routes weighted 3 and 1 with 400
  agents: the split is within 5 percentage points of 75 %. A profile
  that sets a per-agent model field (for example `time_gap`): agents of
  that profile carry it. Pre-movement of arrivals counts from creation.
  Review Focus 5.
- [ ] **Step 2: Implement.** Per-agent model fields in a profile are now
  supported; remove that "not supported yet" check for the native
  engine.
- [ ] **Step 3: Commit** `Create arrivals and mixed populations`.

### Task 6: Lift the remaining limits

**Files:** `src/jupedsim_scenarios/engine.py`, `format_v3.py`,
`runner.py` (`Scenario.plot`, `walkable_polygon`, `summary`),
`tests/test_engine_limits.py`

- [ ] **Step 1: Failing tests.** A closed route `[a, b]` runs to
  `max_time` with every agent visiting `a` and `b` alternately; status
  is `completed` when `max_time` is reached with nobody waiting to be
  created (a closed route is not a timeout). A scenario without exits
  and with closed routes runs. A start area without a route in a
  scenario without exits is a `ScenarioFormatError` at
  `start_areas.<id>`. A target with two separate areas on one floor
  runs. `Scenario.plot(region="upper")` draws one region and
  `plot()` on several regions draws one panel per floor; `summary()`
  counts a density on a connector.
- [ ] **Step 2: Implement.** On the native engine none of the "not
  supported yet" errors remain.
- [ ] **Step 3: Commit** `Run closed routes and scenarios without exits`.

### Task 7: Compare, switch, re-record

**Files:** `scripts/compare_engines.py` (create),
`docs/dev/2026-11-29-engine-comparison.md` (create), `runner.py`,
`tests/golden/`, `tests/test_golden_run.py`

- [ ] **Step 1: Comparison.** Run every v3 scenario in `tests/` and
  `examples/` on both engines with its own seed and three more. Table
  per scenario: agents, evacuation time old and new (mean and range over
  seeds), relative difference, wall time old and new. Write it to the
  comparison document with one paragraph per scenario whose mean
  evacuation time differs by more than 10 %, saying why (gate order,
  hold position, exit choice by travel time, congestion at a steered
  point against an area).
- [ ] **Step 2: Stop and report** if a difference has no explanation.
  The maintainer reads the table before the switch; this is the one
  planned pause of the plan.
- [ ] **Step 3: Switch.** The native engine becomes the only one the
  runner uses; the `engine=` argument goes.
- [ ] **Step 4: Re-record** all golden entries; add `staircase` and the
  wall scenario of Task 2 as new entries. Commit body: the table.
- [ ] **Step 5: Commit** `Run scenarios on the native engine`.

### Task 8: Remove the old engine

**Files:**
- Delete: `src/jupedsim_scenarios/engine_input.py`,
  `simulation_init.py`, `direct_steering_runtime.py`, the old loop
  helpers in `runner.py`, `ScenarioRunner._from_engine_input`
- Create or extend: the module that now owns the sampling helpers the
  engine imported (`population.py` or `spawning.py`)
- Modify: `scripts/convert_legacy_scenario.py`,
  `scripts/record_agent_params_baseline.py`, `__init__.py`, tests

- [ ] **Step 1:** Move what the native engine imports from the old
  modules into its own modules; keep `sample_flow_arrival` and
  `sample_flow_arrival_with_profile` importable from the package.
- [ ] **Step 2:** The converter reads old files with private helpers of
  the old engine. Copy the ones it needs into the script, so it no
  longer imports the library's internals. Its golden round-trip test
  compared against hashes of the old engine; replace it by "the
  converted document equals the committed v3 fixture" for every entry of
  `tests/legacy_inputs/`.
- [ ] **Step 3:** Tests that pin internals of the old engine: port the
  ones that state a user-visible rule to the native engine and delete
  the rest. List both groups in the commit body.
- [ ] **Step 4:** Full suite, ruff, mypy. Commit
  `Remove the steering engine`.

### Task 9: Documentation

**Files:** `docs/source/format.rst`, `docs/source/concepts.rst`,
`README.md`, notebooks, `CHANGELOG.md`,
`docs/dev/2026-11-29-scenario-format-design.md`

- [ ] **Step 1:** `format.rst`: remove "What runs today" limits that are
  lifted; describe waiting position, first-in-first-out gates, exit
  choice by travel time, the trajectory columns, run-local agent ids;
  bring the list of differences between spec and code down to what
  remains.
- [ ] **Step 2:** A how-to notebook on the staircase: load, run, plot
  the regions an agent crosses.
- [ ] **Step 3:** Execute all notebooks and rebuild the docs; update
  text where a quoted result changed, with the comparison document as
  the reason.
- [ ] **Step 4:** Changelog: the new engine, what changes in results
  and why, the new trajectory columns, the removed modules, the lifted
  limits.
- [ ] **Step 5: Commit** `Document the native engine`.

---

## Done when

- Acceptance scenario 3 (staircase) runs: every agent crosses
  `upper, stair_upper, landing, stair_lower, ground` and leaves.
- Acceptance scenario 2 (two windows) still creates agents at 0 to 4 s
  and 65 to 69 s; the waiting corridor's agents still wait at least 5 s.
- No "not supported yet" error remains for a valid v3 document.
- The same scenario and seed give the same trajectory table in a fresh
  process, in a reused one and under `run_sweep` with two workers.
- 500 agents on one floor run at least as fast as on `main` today.
- `engine_input.py`, `simulation_init.py` and
  `direct_steering_runtime.py` are gone.
- ruff, mypy, the suite, all notebooks and the docs build pass.

## Not in this plan

- The web app (plan C): export, importer, the app's own spawner, and the
  app's call into the old engine's entry point.
- An editor for levels and connectors (spec step 5).
- Truncated distributions and setters for routes, profiles and
  pre-movement on `Scenario`.
