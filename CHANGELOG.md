# Changelog

All notable changes to `jupedsim-scenarios` are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

The library now runs on JuPedSim 2.0 and no longer on JuPedSim 1.4. It
stays a separate package built on JuPedSim. The core installs with
`jupedsim`, `shapely`, `numpy` and `joblib` only.

Scenarios are now files of the scenario format version 3, one
`scenario.json` described in `docs/source/format.rst`. Files of the
earlier format are no longer loaded.

Scenarios run on JuPedSim's own targets and routes: every exit and
waypoint is a JuPedSim target, and agents follow routes to the targets'
areas instead of being steered to a point. This is what lets several
floors, exit choice by travel time and closed routes run. The same
scenario and seed give other results than before; see "Changed".

### Added

- Scenario format version 3: one `scenario.json` that runs on its own,
  with regions and connectors, exits and waypoints made of areas, zones,
  start areas with an initial population and arrival windows, agent
  profiles, routes, and an `editor` object the library ignores and
  keeps. The reference page is `docs/source/format.rst`.
- A JSON Schema for the format, `jupedsim_scenarios/schema/scenario-v3.json`,
  with the `$id` `https://scenarios.jupedsim.org/schemas/scenario/v3.json`.
- `validate(document)` checks a document in Python and raises
  `ScenarioFormatError` with the path of the first entry that breaks a
  rule, for example `start_areas.office.initial.number`.
- Several regions joined by connectors (floors, landings, stairs) run.
  Any area names its region, which may be a connector; a zone without a
  boundary covers its whole region.
- An exit or waypoint may have several areas, also in different
  regions; each agent walks to the one with the lower travel time.
- Closed routes, which do not end in an exit, run: their agents start
  again at the first target until `max_time`. A scenario needs no exit
  if every start area has routes. A route may name a target more than
  once. Such a run that reaches `max_time` with only agents on closed
  routes left has the status `completed` and counts as a success;
  `metrics["all_evacuated"]` stays false.
- An agent profile may set any per-agent field of the model, such as
  `time_gap`. Constant values and Gaussian means must lie in the
  model's range, checked at set-up with the path of the field; Gaussian
  draws are clipped to that range, each field on its own.
- Each value has one place in the file. Model-level parameters go in
  `model.parameters` and per-agent fields in `model.agent_defaults`; a
  name in the other section is rejected with the section it belongs to.
  A profile distribution holds `distribution`, `mean` and, for a
  Gaussian, `std`, and no bounds. An exit can only be the last target of
  a route, and an arrival window starts before `simulation.max_time`. A
  radius or desired speed, in `model.agent_defaults` or as the mean of a
  profile, must be above 0, and a start area's `profiles` lists at least
  one profile, each once.
- `CollisionFreeSpeedModel` (`CollisionFreeSpeedModelV2` in 0.11.0)
  takes the per-agent field `neighbor_repulsion_anisotropy` of JuPedSim
  2.0. Without a value the library uses JuPedSim's own default, 0.5.
- `Scenario.plot(region=...)` draws one region or connector. A scenario
  of several regions is drawn as one panel per region that is not a
  connector (a landing gets its own panel), and `plot()` then returns a
  list of Axes; trajectories are split by region.
- `Scenario.regions`, `Scenario.start_areas`, `Scenario.seed` and
  `Scenario.model_type` as properties over the document,
  `Scenario.set_initial_count` and `Scenario.set_arrivals`.
- `ScenarioResult.arrivals_not_created`, the number of declared
  arrivals a run did not create before it ended.
- A how-to notebook that runs the staircase example on two floors.
- `scripts/convert_legacy_scenario.py`, a development script that
  converts a scenario of the old format and lists what it could not
  carry over faithfully.

### Changed

- Results differ from earlier releases for the same scenario and seed:
  JuPedSim 2.0 replaces 1.4, and agents are routed to the area of their
  next target by JuPedSim's floor field instead of being steered to a
  point of it. `docs/dev/2026-11-29-engine-comparison.md` compares both
  ways of routing on JuPedSim 2.0 over the scenarios of the repository:
  every scenario differs by less than 10 % in mean evacuation time; the
  largest difference is the faster-is-slower example, +7.2 % on four
  seeds and +5.4 % on twenty. Those scenarios have one exit each and no
  throughput limit or closed route. A 500-agent room with a 4 m exit
  area set directly into its wall evacuates in 65 s against 92 s, about
  30 % faster (9.3 against 6.2 agents/s). Agents leave along the whole
  exposed edge of such an area; we have not isolated how much of the
  difference comes from that. When the flow through an opening
  matters, model the door as a gap in the wall with the exit area behind
  it (5.5 agents/s in the same room), or set `max_throughput`.
- `CollisionFreeSpeedModel` uses JuPedSim's default 0.5 for
  `neighbor_repulsion_anisotropy` when a scenario does not set it,
  instead of 0 (the isotropic repulsion of JuPedSim 1.4): neighbours
  in front repel more than those beside. Results of every scenario on
  this model that does not set the field change. A scenario converted
  with `scripts/convert_legacy_scenario.py` does not get the field
  either, so it runs with 0.5; set
  `model.agent_defaults.neighbor_repulsion_anisotropy` to 0 for the
  repulsion it had before.
- A start area without routes sends each agent to the exit with the
  lowest travel time from where it is created. Before, an agent went
  through every waypoint with a behaviour, in file order, and then to
  the exit nearest in a straight line. A waypoint is now used only by
  the routes that name it.
- An exit or waypoint area thinner than a threshold depth, the largest
  agent radius plus 0.35 m (0.55 m for the default radius), and holding
  no floor-field cell an agent can stand in, is swept by that depth
  across its thin direction, each part only as far as the first wall,
  before JuPedSim gets it, so that agents can reach it: JuPedSim tests
  arrival on its 0.2 m floor-field cells, and agents keep a little away
  from walls. Agents then arrive up to that depth before the drawn edge:
  one created in that band of a thin exit leaves at once. Plots and
  checks use the area as drawn.
- An agent that reaches a waiting waypoint walks to a point inside the
  area, and its wait starts once it stands inside the area as drawn;
  it stays at that point until its time is up. At a thin area no agent
  can stand inside, the wait starts on arrival. Gaussian waits are
  drawn per agent and visit, with a floor of 0.1 s.
- A throughput limit queues agents first in, first out and lets them
  through on a schedule of one every `1 / max_throughput` seconds,
  shared across the target's areas, so the limit is met on average, also
  with a large `dt` or an interval shorter than `dt`; a gate that stood
  idle saves up no releases. At an exit the agent is removed where it
  stands when it is let through, so in a playback it can disappear just
  before the exit area (0.28 m in the one case we measured; up to the
  threshold depth before a thin exit's drawn edge).
- A zone multiplies each agent's own desired speed; where zones
  overlap, the factor furthest from 1 applies. Pre-movement holds an
  agent at desired speed 0.
- An arrival that is not strict tries at most 8 positions per time step
  to find room; a strict one tries all.
- If the initial agents of a start area do not fit at the first random
  placement, the library tries up to four more seeds derived from the
  run's seed. If all fail, the set-up stops with `ScenarioFormatError`
  at the start area, saying how many agents could be placed.
- `ScenarioResult.trajectory_dataframe()` has the columns
  `frame, id, x, y, z, region` (the v3 region id), for all regions, also
  for a scenario of one region. Agent ids are 1..N in the order the
  agents of the run were created, in the table, in
  `ScenarioResult.visualise()` and in a sweep saved and loaded again.
  The same scenario and seed give the same table in a fresh process, in
  a reused one and in `run_sweep` with several workers. `z` is computed
  from the geometry: a region's height, and on a connector linear
  between the heights of the regions it joins.
- `SweepResult.load` refuses a file saved by an earlier version, which
  lacks the agent id maps and region heights; run the sweep again.
- The placement check of `scale_agents` places the agents as a run
  with the scenario's seed does, so it accepts a count exactly when that
  run places it.
- `validate_agent_parameters(document)` checks a v3 document: every
  field of `model.agent_defaults` and of each profile must belong to the
  model and lie in its range, and for the generalized centrifugal force
  model the effective `b_max` must not be below `b_min` (compared by
  their means, for each pair an agent can get; the pair of
  `model.agent_defaults` alone only when a start area has no profiles).
  An agent whose Gaussian draws give `b_max` below `b_min` gets the
  larger of the two as `b_max`. It raises
  `ScenarioFormatError` with the path. It no longer takes `model_type`
  and the settings.
- `pandas` and `pedpy` are no longer installed with the library. They
  are part of the `viz` extra: `pandas` for
  `ScenarioResult.trajectory_dataframe()` and `SweepResult.to_dataframe()`,
  `pedpy` because JuPedSim's animation helper behind
  `ScenarioResult.visualise()` imports it.
- `Scenario.plot(trajectories=...)` draws the agent paths with
  matplotlib and no longer needs PedPy.
- The library requires `jupedsim>=2.0` and Python 3.12 or newer.
- Trajectories are written as HDF5, the only format JuPedSim 2.0 writes.
  `ScenarioResult.sqlite_file` is now `trajectory_file`, the
  `sqlite_path` column and key of a sweep are now `trajectory_path`, and
  trial files are named `trial_<index>.h5`.
- Model names are the JuPedSim 2.0 class names, in the scenario file
  and in `Scenario.model_type`. `CollisionFreeSpeedModel` now selects
  the JuPedSim 2.0 class of that name, the earlier
  `CollisionFreeSpeedModelV2`. The original collision-free speed model
  is `CollisionFreeSpeedModelTordeux2016`, and
  `CollisionFreeSpeedModelV3` is now `MotivationCollisionFreeSpeedModel`.
  Model parameters lose their prefixes (`gcfm_`, `sfm_`, `v2_`, `wd_`,
  ...); `set_model_params` takes the names of the current model, for
  example `time_gap`, and raises `TypeError` for any other name.
- `CollisionFreeSpeedModel` (`CollisionFreeSpeedModelV2` in 0.11.0)
  without a value for the neighbor repulsion uses the library default
  (2.6) instead of the JuPedSim 1.4 default (8.0).
- `load_scenario` reads a `scenario.json` file, a directory holding one,
  or a ZIP archive holding one, and validates it; `source_path`, shown
  by `summary()`, keeps the path as it was given. `save_scenario`
  validates the scenario and writes `scenario.json`: a path ending in
  `.json` is that file, a `.zip` path gets a ZIP holding it, any other
  path is a directory that receives it. The document's key order and its
  `editor` object are kept.
- `Scenario` holds the v3 document as `raw` and nothing else; it is
  built as `Scenario(raw=document, source_path=None)`. `sim_params` is a
  read-only view; set values with `seed`, `max_simulation_time`,
  `set_model_params` or `raw`.
- Renamed public names, without aliases:

  | Before | Now |
  |---|---|
  | `Scenario.distributions` | `Scenario.start_areas` |
  | `Scenario.add_distribution` | `Scenario.add_start_area` |
  | `Scenario.remove_distribution` | `Scenario.remove_start_area` |
  | `Scenario.list_distributions` (rows with `flow`) | `Scenario.list_start_areas` (rows with `arrivals`) |
  | `Scenario.set_agent_count` | `Scenario.set_initial_count` |
  | `Scenario.set_flow_schedule` | `Scenario.set_arrivals` (windows `{"start", "end", "number"}`) |
  | `max_agents_for_distribution` | `max_agents_for_start_area` |
  | `capacity.distribution_walkable_area` | `capacity.start_area_walkable_area` |
  | the `distribution_id` keyword of the setters | `start_area_id` |
  | `Scenario.stages`, `add_stage`, `remove_stage`, `list_stages` | `Scenario.waypoints`, `add_waypoint`, `remove_waypoint`, `list_waypoints` |
  | `Scenario.set_checkpoint_waiting_time` | `Scenario.set_waypoint_waiting_time` |
  | `Scenario.journeys` | `Scenario.routes`, a read-only mapping of route id to `{"targets": [...]}` |
  | `plot(show_journeys=...)` | `plot(show_routes=...)` |

  `summary()`, the HTML summary and the plot legend say "Waypoints" and
  "Routes".
- Ids generated by `add_*` follow the section: `start_area_0`,
  `exit_0`, `waypoint_0`, `zone_0`. Exits and waypoints share one id
  namespace.
- `add_waypoint(..., waiting_time=t)` stores the wait as
  `{"distribution": "constant", "mean": t}`, and `add_exit` leaves out
  `max_throughput` when it is 0. `set_waypoint_waiting_time` refuses a
  waypoint with a throughput limit. `remove_exit` and `remove_waypoint`
  refuse a target that a route names.
- `set_agent_params` writes radius and desired speed to the start
  area's own agent profile; a profile shared with other start areas is
  copied first, and an area that mixes several profiles is refused with
  `PopulationMixError`. It writes only the fields it is given, so the
  others keep following `model.agent_defaults` (which receives the
  value used so far where it lacks radius or desired speed); called
  without arguments it changes nothing.
- `scale_agents` scales `initial.number` and every window's `number`;
  `mode="flow"` stretches the windows and leaves the initial population
  alone.
- The golden-run baselines in `tests/golden/expected.json` are recorded
  with this library on JuPedSim 2.0. Fixtures for two windows next to an
  initial population, the staircase and exit choice by travel time are
  added.

### Removed

- The `jps-scenarios` command (`run`, `sweep`, `report`) and the module
  `jupedsim_scenarios.cli`. Use `run_scenario`, `run_sweep` and
  `run_local` from Python.
- `jupedsim_scenarios.report` and its HTML report. Analysis is done with
  PedPy on the trajectory files.
- The modules `jupedsim_scenarios.simulation_init` and
  `jupedsim_scenarios.direct_steering_runtime`, which steered agents to
  points, with `initialize_simulation_from_json`,
  `dry_run_static_placement`, `uses_complete_config`,
  `fallback_placement_index`, `build_agent_path_state`, the aliases
  `random_point_in_polygon`, `find_nearest_exit`, `sample_agent_values`
  and `clip_exit_to_walkable`, and the runner's `spawning_info` with its
  `stage_map`, `agent_profiles` and `agent_journeys` maps. The library
  creates no JuPedSim stages or journeys. A caller of
  `initialize_simulation_from_json`, such as the web application of this
  project, stays on an earlier release until it runs scenarios with
  `run_scenario`. `sample_flow_arrival` and
  `sample_flow_arrival_with_profile` stay importable from
  `jupedsim_scenarios`.
- `validate_population`, `attach_population_groups`, `MIX_KEY` and
  `SUPPORTED_DISTRIBUTIONS` of `jupedsim_scenarios.population`.
- `AgentParameterError`. Agent parameters outside their range raise
  `ScenarioFormatError` with the path of the field.
- `ScenarioResult.as_pedpy_trajectory()`. Build the PedPy object with
  `pedpy.TrajectoryData(data=result.trajectory_dataframe(), frame_rate=result.frame_rate)`.
- `create_agent_parameters`. `create_agent_state(model_type, params,
  global_params)` returns the JuPedSim 2.0 model state and takes no
  position, journey or stage.
- The `ori_x` and `ori_y` columns of `trajectory_dataframe()`. JuPedSim's
  HDF5 trajectory does not store the orientation.
- Loading scenarios of the old format (a JSON file with `distributions`
  and `journeys_v2`, a separate `.wkt` geometry, or a JSON file with
  `walkable_area_wkt`). `load_scenario` raises `ScenarioFormatError` at
  `format_version` for such a file. Open it in the web editor, which
  converts it to format 3, and download it again.
- `Scenario.walkable_area_wkt`. Read `Scenario.walkable_polygon` (one
  region) or `Scenario.regions`; change the geometry in
  `scenario.raw["geometry"]["regions"]`.
- The `set_agent_params` keys `number`, `distribution_mode`,
  `percentage`, `use_flow_spawning`, `flow_start_time`, `flow_end_time`
  and `agent_parameter_overrides`. They raise `TypeError`; use
  `set_initial_count`, `set_arrivals` or agent profiles.

### Fixed

- Numpy numbers, such as the values of a sweep axis built with
  `np.arange`, are accepted wherever the file or a setter expects a
  number or an integer, and are stored as plain Python numbers, also
  when they are in a document given to `Scenario(raw=...)`, so the
  scenario saves as JSON. Before, `set_initial_count` and
  `set_arrivals` refused a numpy integer. A boolean is not accepted as
  a count.
- Two runs of one scenario with arrivals and one seed in one process,
  for example the trials of a sequential `run_sweep`, give the same
  trajectory. Before, arrivals drew their target and route from
  JuPedSim's agent ids, which count per process.
- A run that ends with declared arrivals not created reports status
  `timeout` and no success. Before, it reported `completed` once the
  created agents had left.
- Arrivals in a scenario without routes were not created, and the run
  was reported as completed with zero agents. They are now created and
  head for the exit with the lowest travel time.
- Arrivals are created inside their own window. Arrival `k` of a window
  is due at `start + k * (end - start) / number`. Before, the agents of
  all windows were spread over the span from the first start to the
  last end, also between the windows.
- A start area with an initial population and arrivals creates both.
  Before, the initial population of a flow area was not created.
- Arrivals get a pre-movement time. Its clock starts when the arrival is
  created; the clock of an initial agent starts at time zero. Before,
  arrivals moved off at once.
- Pre-movement works without the web app. The sampler was imported from
  a module that only the web app has; it is now part of the library.
- A strict arrival window stops the run with an error when one of its
  arrivals cannot be created at its due time. Before, `strict_spawning`
  was passed on but had no effect.
- A blocked arrival of a window that is not strict is created as soon
  as the start area has room, also after its window has ended.
- A window is no longer rejected at set-up for its arrival rate unless it
  is strict. A strict window whose arrivals are due more often than once
  per time step is rejected.
- A set-up error of a start area that has routes stops the run. Before,
  the error was logged as a warning and the run went on without that
  start area's agents, for example for a strict window that is too dense
  or a start area too narrow for one agent.

## [0.11.0] — 2026-11-07

### Added

- `spawning_info["agent_profiles"]` maps every initially placed agent to
  the population profile it was sampled from, or `None` for an area
  without a population mix. Both spawn paths fill it, so playback can
  colour agents by group.
- `sample_flow_arrival_with_profile` returns `(radius, v0, profile)` for
  one flow arrival, so callers that spawn flow agents can record the
  profile too. `sample_flow_arrival` and `sample_agent_values` draw the
  same values from the same random stream as before, so trajectories do
  not change.

## [0.10.0] — 2026-11-07

### Added

- **Population profiles.** A scenario may carry a top-level
  `population_profiles` map (`{id: {desired_speed, radius, ...}}`) and a
  spawn area may carry `parameters.population_mix`, a list of
  `{"profile": id, "share": int}` with integer shares of at least 1
  totalling 100. When a mix is present it exclusively owns radius and
  desired speed for the area. Fixed-count areas assign groups by
  largest-remainder counts shuffled with the seed; flow areas draw one
  seeded profile per arrival. Areas without a mix behave as before.
  Placement spacing uses twice the largest effective mean radius, a
  heuristic that does not guarantee non-overlap.
- Five bundled presets (`general_population`, `children`,
  `young_people`, `adults`, `older_adults`) with desired speeds derived
  from RiMEA 4.0.0 section 3.2.2.2 Abb. 3 (after Weidmann 1992), read
  from the figure. Age bands, the constant radius of 0.2 m, the Gaussian
  shape and the derivation method are application choices. The derived
  values were reviewed by the maintainer on 2026-11-07.
- `PopulationMixError`, `load_population_presets`, `allocate_counts` and
  `sample_flow_arrival` are exported.

## [0.9.1] — 2026-11-05

### Fixed

- A start area that crosses an obstacle by a few centimetres no longer
  fails the run. Pieces of the clipped spawn area too thin to hold one
  agent are skipped instead of raising jupedsim's "first point could not
  be placed" error. If no piece can hold an agent, the run stops with a
  message saying so instead of spawning fewer agents than requested.

## [0.9.0] — 2026-10-29

### Added

- **Per-area agent parameter overrides.** A spawn area may carry
  `parameters.agent_parameter_overrides`, shaped
  `{"<model_type>": {"<jupedsim_field>": <number>}}`. Absent means the
  area inherits the global settings. Initial placement and flow
  spawning resolve the same values.
- `set_agent_params(agent_parameter_overrides=...)` merges overrides per
  model and field; `None` resets a field to the global default.
- `v2_strength_geometry_repulsion` (5.0) and
  `v2_range_geometry_repulsion` (0.02) settings keys for
  CollisionFreeSpeedModelV2. Defaults equal JuPedSim's, so no run
  changes.
- `AgentParameterError` and `validate_agent_parameters` are exported.
- `Scenario.overriding_areas(field)` lists the labels of spawn areas
  whose overrides set `field` for the active model.

### Changed

- A sweep or `set_model_params` call that changes a default which a
  spawn area overrides now logs a warning naming the area; the area
  keeps its override.
- Invalid overrides, and inherited settings outside the per-field
  bounds, now raise `AgentParameterError` before placement. Scripts that
  set out-of-range defaults used to run and now fail early.
- NumPy real numbers are accepted as override values.
- Intentional corrections: some library bounds are stricter than
  JuPedSim's own checks. CollisionFreeSpeedModelV2 now needs
  `range_neighbor_repulsion` and `range_geometry_repulsion` above 0 and
  `strength_neighbor_repulsion` and `strength_geometry_repulsion` of at
  least 0. SocialForceModel needs `mass`, `reaction_time` (settings key
  `relaxation_time`) and `force_distance` (`agent_range`) above 0.
  JuPedSim accepted these values, but they divided by zero or had no
  physical meaning, so they are rejected rather than migrated.

### Compatibility

- Scenarios without overrides resolve the same agent parameters as
  0.8.0.

## [0.8.0] — 2026-10-29

### Added

- **Agent-parameter keys for CollisionFreeSpeedModel (V1), V3 and
  AnticipationVelocityModel.** Accepted in `simulationParams` and by
  `set_model_params`. Defaults equal JuPedSim 1.4.2's own defaults.
  - V1: `csm_time_gap` (1.0).
  - V3: `v3_time_gap` (1.0), `v3_strength_neighbor_repulsion` (8.0),
    `v3_range_neighbor_repulsion` (0.1), `v3_strength_geometry_repulsion`
    (5.0), `v3_range_geometry_repulsion` (0.02), `v3_range_x_scale`
    (20.0), `v3_range_y_scale` (8.0), `v3_theta_max_upper_bound` (1.57),
    `v3_agent_buffer` (0.0).
  - AVM: `avm_time_gap` (1.06), `avm_strength_neighbor_repulsion` (8.0),
    `avm_range_neighbor_repulsion` (0.1), `avm_wall_buffer_distance`
    (0.1).
- `set_model_params` also accepts `reaction_time`.

### Fixed

- **V3 ignored all model settings.** Its agents now read the `v3_*` keys.
- **AVM time gap was fixed at 1.06**, and the neighbor repulsion and wall
  buffer were never set. Agents now read the `avm_*` keys.
- **`set_model_params(anticipation_time=...)` had no effect** on AVM
  agents. `anticipation_time` now wins over `T`, and `reaction_time`
  over `s0` (fallbacks stay 1.0 and 0.3).
- **CollisionFreeSpeedModel (V1) time gap was never read from settings;**
  it now comes from `csm_time_gap`.

### Compatibility

- Scenarios that never set the new keys resolve identical agent
  parameters, because the defaults equal JuPedSim's. Intentional
  exception: scripts or configs that set AVM `anticipation_time` or
  `reaction_time` now take effect. The `csm_time_gap`, `v3_*` and
  `avm_*` keys are new; `set_model_params` rejected them before.
- The shared keys (`time_gap`, `strength_neighbor_repulsion`,
  `range_neighbor_repulsion`, `mass`) are not read when building V1, V3
  or AVM agents. V1's model-wide neighbour repulsion still comes from
  `strength_neighbor_repulsion` and `range_neighbor_repulsion`, as
  before.

## [0.7.4] — 2026-10-24

### Fixed

- **CollisionFreeSpeedModelV2 time gap `T`.** Agents now take `time_gap`
  from the model parameters (`simulationParams.time_gap`, or
  `set_model_params(time_gap=...)`) instead of a hard-coded 1.0, which
  stays the default.

## [0.7.3] — 2026-09-05

### Added

- **`run_local(scenario, out_dir=..., seeds=..., ...)`.** The library form
  of `jps-scenarios sweep`: loads and optionally scales the scenario, runs
  the seeds, writes `scenario.json` and `sweep.json` next to the trial
  sqlites, fills `sweep.meta` and returns the `SweepResult`. It prints
  nothing; a `progress` callback carries per-trial completion. The CLI
  now calls it, so the output layout that `build_report` reads is
  defined once.

### Changed

- **Live progress in parallel sweeps.** `run_sweep` and
  `run_sweep_from_factory` with `workers > 1` now invoke `progress` as
  each trial completes, in trial order, instead of reporting every trial
  at the end. Results, ordering and on-disk layout are unchanged.

## [0.7.2] — 2026-09-05

### Fixed

- **The CLI no longer prints the library's INFO log lines.** PedPy 1.5
  installs a root logging handler at INFO on import, which turned every
  sweep trial into a per-distribution parameter dump. `jps-scenarios`
  now lowers the library logger to WARNING in the parent and in sweep
  worker processes; `--verbose` restores the old output.

## [0.7.1] — 2026-09-05

### Fixed

- **`Scenario.scale_agents(mode="count")` dry-runs the real placer.** The
  capacity formula is the app's UI estimate and is optimistic against
  `jps.distribute_by_number`: a scaled count could pass the check and then
  fail at placement inside the run. After the formula check, every static
  start area whose count changes is now placed with the same spawn area,
  radius, distances and seed derivation as the run (shared helpers in
  `simulation_init`), and `CapacityError` reports the placeable count
  ("requested 20, fits 17 with this seed"). The check is seed-specific and
  the sweep applies it once for the base seed; a per-seed placement
  failure is still possible and lands as a failed trial.
- **`run_sweep` no longer aborts on a raising trial.** An exception from one
  trial (sequential or `workers>1`) is captured as a failed `Trial` with
  `status="error"` and the exception text in `message`; the sweep completes
  and `sweep.json` is written. `jps-scenarios sweep` exits 1 only when
  every trial failed, and `report` renders the Failures section from such
  a sweep while the other sections degrade gracefully.

## [0.7.0] — 2026-09-04

### Added

- **`Scenario.scale_agents(factor, mode="count" | "flow")`** for the local
  stress-test path. `count` multiplies every start area's `number`,
  `initial_number` and flow-schedule numbers and refuses with
  `CapacityError` when a static start area would overflow the app's
  capacity rule; `flow` keeps the spawn rate and stretches the flow
  window instead. The rule and `PRACTICAL_PACKING_FACTOR` live in the new
  `jupedsim_scenarios.capacity` module, which the web app mirrors.
- **`jps-scenarios sweep`**: seed sweep over an exported zip or directory
  with `--seeds`/`--seed-start`/`--seed-end`, `--scale`, `--scale-mode`,
  `--workers`, `--dt`, `--every-nth-frame` and `--out`. Writes per-trial
  sqlites, a `scenario.json` snapshot and `sweep.json` (with scale, mode,
  seeds and wall clock in `meta`).
- **`jps-scenarios report`**: one self-contained HTML report from a saved
  sweep (time until all arrived, per-exit flow, arrival curve, mean
  Gaussian density, failures). Needs the `viz` extra.
- `run_sweep` accepts `dt` and `every_nth_frame`; `SweepResult` gained a
  persisted `meta` dict with `wall_clock_s`.
- Golden-run tooling: per-model fixtures under `tests/golden/fixtures/`,
  `tests/golden/hash_trajectory.py`, `scripts/golden_record.py` and
  `tests/test_golden_run.py`; `expected.json` is recorded from the web app's production run path (`backend/scripts/golden_record.py` there).

### Changed

- `dt` now falls back to the scenario's `simulationParams.dt` (as the web
  app exports it) when not passed explicitly, so a local run matches the
  in-app run for models with a non-default step (WarpDriverModel: 0.05).

## [0.6.7] — 2026-08-09

### Fixed

- **Waiting-stage targets were sampled from different regions on the first
  hop vs. later hops.** The runtime picker floored target clearance at
  `max(0.05, 0.8 · radius)` while the initial picker also includes
  `reach_penetration` — 0.25 vs 0.16 m at the default radius. On a small
  polygon the two could even take different code branches (eroded-polygon
  sample vs. unbuffered fallback). The runtime picker now includes
  `reach_penetration` too, so every hop samples the same region. (#80)
- **Fallback first-hop targets are picked with the same rule as every
  later hop.** Both fallback spawn sites assigned the first target with a
  raw random interior point while the runtime uses the transit/waiting
  rule (centroid for transit stages), so the same checkpoint was aimed at
  differently depending on its position in the chain. (#76)
- **Unused checkpoints silently rewrote routing for the whole population.**
  A scenario with `checkpoints` but no `journeys_v2` chained *every*
  checkpoint, in JSON insertion order, into the nearest exit — so a stage
  drawn in the editor and never wired into a journey became a mandatory
  waypoint for all agents. The chain now carries only checkpoints that do
  something: `waiting_time > 0`, `speed_factor != 1`, or throttling with a
  positive `max_throughput`. Inert checkpoints fall back to
  straight-to-nearest-exit, and #8's `waiting_time` behavior is unchanged
  and pinned by a regression test. On a 40 × 20 m hall (3 inert 0.49 m
  checkpoints, 2 exits, no journeys) evacuation drops from 227.6 s to
  23.1 s at 40 agents, exactly matching the same scenario authored with no
  checkpoints at all. This is a value test, not a declared intent: a
  checkpoint meant as a pure waypoint is indistinguishable from a forgotten
  one in the current schema and is dropped too — express such a route as a
  `journeys_v2` sequence. (#76)

### Changed

- The fallback chain's ordering semantics are now stated rather than
  inherited: one chain shared by the whole population, in scenario JSON
  insertion order, ending at the exit nearest each agent's spawn point.
  Spawn position deliberately does not reorder the checkpoints, so a given
  JSON always routes the same way. (#76)
- Journey-less distributions on the `journeys_v2` path go straight to the
  nearest exit by design. The checkpoint-chain filter there could never
  match (`_add_stages` stamps no `stage_type`) and has been removed;
  checkpoint chaining is solely the fallback initializer's job. No
  behavior change. (#79)
- The fallback (no `journeys_v2`) path assigns each agent the exit nearest
  its spawn point, once, by straight-line distance. This is now accepted
  as best-effort behavior: scenarios that care about exit choice should
  define journeys. (#77, #81 — closed as won't-fix)

## [0.6.6] — 2026-07-21

### Fixed

- **`CollisionFreeSpeedModelV2` crashed on every run.** The model builder
  passed `strength_neighbor_repulsion` / `range_neighbor_repulsion` to the
  upstream V2 constructor, which takes no arguments in jupedsim 1.4.2 —
  those params are per-agent (`CollisionFreeSpeedModelV2AgentParameters`,
  populated in `simulation_init` from `sim_params`). The builder now
  constructs the bare model; the same knobs still reach agents through
  the per-agent path. A parametrized construct-every-builder test pins
  the registry against upstream signature drift. (#75)

## [0.6.5] — 2026-07-21

> Versioning note: from this release on the project follows strict
> [SemVer](https://semver.org/) — three components, features bump MINOR,
> fixes bump PATCH. The four-part `0.6.4.x` scheme is retired; `0.6.5`
> orders above `0.6.4.5` under both SemVer and PEP 440.

### Fixed

- **`desired_speed` mean and spread silently dropped at spawn.** The
  reduced distribution-parameter views in `simulation_init`
  (`_process_distributions` and the flow-spawn builder) whitelisted only
  legacy `v0`/`v0_std`/`v0_distribution` keys, while the public API
  stores canonical `desired_speed*` names. Scenarios authored via
  `add_distribution` (or loaded from modern JSON) spawned every agent at
  the 1.2 m/s default with no Gaussian spread, on all spawn paths; the
  `set_agent_params` compat mirror masked the bug for sweeps. Canonical
  keys are now read first with legacy fallback. Same fix class as the
  `strict_spawning` drop (#67). (#73, #74)

## [0.6.4.5] — 2026-07-20

### Added

- **WarpDriver model tuning via `sim_params`.** The `WarpDriverModel`
  builder previously discarded `sim_params`, so the model always ran with
  upstream defaults and agent radius was the only lever. The six
  constructor knobs are now forwarded as `wd_`-prefixed keys
  (`wd_time_horizon`, `wd_step_size`, `wd_sigma`, `wd_time_uncertainty`,
  `wd_velocity_uncertainty_x`, `wd_velocity_uncertainty_y`), accepted by
  `set_model_params()` and sweepable via `run_sweep`. Defaults match
  jupedsim 1.4.2, so existing scenarios behave identically. (#72)

### Docs

- **"Coming from vanilla JuPedSim" tutorial.** New how-to notebook
  (`examples/howtos/12_from_vanilla_jupedsim.ipynb`) running the same
  bottleneck study twice — ~45 lines of vanilla `jupedsim` vs ~10 lines
  here on identical geometry — plus a parameters × seeds `run_sweep`
  payoff. Linked from the README and the docs how-to index. (#71)

## [0.6.4.4] — 2026-07-08

### Added

- **Per-agent journey attribution.** `spawning_info` now carries an
  `agent_journeys` map (`agent_id -> original v2 journey id`, or `None` for
  nearest-exit direct-steering agents), recorded at spawn in `_add_agents`.
  The trajectory only stores positions, so the journey each agent was assigned
  by the weighted `journey_weights` draw was previously unrecoverable
  downstream; consumers can now colour dots and count by the actual journey.
  Additive: existing `spawning_info` readers are unaffected. Flow-spawned
  agents (added by the caller mid-run) are not included; the caller records
  those.

### CI

- **Type-check survives numpy 2.5.** numpy 2.5.1's shipped stubs use PEP 695
  `type` statements, which `mypy` rejects under `python_version = 3.11` and
  aborts the whole run on. A mypy override now skips following numpy (stubs
  included), so the unpinned CI upgrade no longer red-lights every PR. No
  runtime or packaging change.

## [0.6.4.3] — 2026-06-06

### Fixed

- **Docs build:** notebooks now call pedpy's jupedsim-sqlite loaders with
  the `trajectory_file=` keyword. pedpy 1.5.0 made
  `load_trajectory_from_jupedsim_sqlite` and
  `load_walkable_area_from_jupedsim_sqlite` keyword-only, so the unpinned
  upgrade broke notebook execution and the Sphinx build during the
  `v0.6.4.2` release. `docs/requirements.txt` now caps `pedpy~=1.5` to keep
  a future breaking release off the tagged build path.

## [0.6.4.2] — 2026-06-04

### Fixed

- **`strict_spawning` opt-in restored.** Both distribution-parameter
  builders (`_initialize_with_fallback` and `_process_distributions`)
  whitelist keys explicitly and silently dropped `strict_spawning`, so the
  flow-spawn deferral always behaved leniently regardless of the setting.
  The key now survives processing, so a blocked placement aborts the run
  when `strict_spawning` is enabled.

## [0.6.4.1] — 2026-05-28

### Fixed

- **Docs build:** added `plotly` to `docs/requirements.txt`. The docs
  workflow installs that file rather than the `viz` extra, so executing
  `02_visualisation.ipynb` (which calls `ScenarioResult.visualise()`)
  raised an `ImportError` and broke the Sphinx build.

### Added

- **README:** visualisation section covering the `viz` extra,
  `Scenario.plot()`, and `ScenarioResult.visualise()`.

## [0.6.4] — 2026-05-28

Visualisation: an interactive run animation and a plan plot that overlays
journeys and agent paths.

### Added

- **`ScenarioResult.visualise()`** — interactive plotly playback of a run
  (agents coloured by speed, with a play button and time slider). Reads
  the run's SQLite directly, subsamples long runs automatically, and
  writes a self-contained file via `save_path="run.html"`.
- **`Scenario.plot()` overlays** — `show_journeys=True` (default) draws
  each journey's route as curved arrows; `trajectories=` overlays the
  agent paths from a `ScenarioResult` (or pedpy `TrajectoryData`) on the
  plan.
- **`examples/howtos/02_visualisation.ipynb`** how-to and a bundled
  `examples/assets/journeys.zip` scenario that exercises both overlays.

### Changed

- **Dependencies:** `plotly` added to the `viz` optional-dependency group.
- **How-tos renumbered** `02`–`10` → `03`–`11` to seat the new
  `02_visualisation` next to `01_inspect_scenario`; doc references updated.
- **Docs:** concepts page now documents the plot overlays and
  `visualise()`.
- **`examples/run_zip.py`:** seed defaults to `None`.

### Fixed

- **`Scenario.plot()` now draws `journeys_v2` routes.** Current web-editor
  exports store routes under `journeys_v2`/`sequence` (which the runtime
  already routes through); the plot only read the legacy
  `journeys`/`stages` shape and silently showed no journeys.

## [0.6.3] — 2026-05-27

Docs and examples polish, plus a friendlier placement-error message.
No public API change.

### Added

- **`examples/run_zip.py`** — a small CLI that loads a scenario ZIP,
  runs it, prints summary metrics (evacuation time, wall-clock time,
  agent counts), and writes `<name>_run.zip` bundling the original
  `config.json` + `geometry.wkt` with the produced
  `trajectory.sqlite`, ready to drop back into the Web-Based JuPedSim
  editor for visualization.

### Changed

- **README:** documented `examples/run_zip.py`; removed the demo GIF
  (the 3-minute intro video covers the same ground).
- **Quickstart notebook:** uses pedpy's `plot_trajectories` and a
  data-driven `vmax` (#62, #63).

### Fixed

- **Placement-failure errors now reference the distribution id, not an
  opaque enumerate index.** The legacy spawn path
  (``_initialize_with_fallback``, used whenever ``journeys_v2`` is
  absent or no distribution carries ``journey_weights``) raised
  ``CRITICAL: Failed to place agents in distribution area 0`` where
  ``0`` was the internal enumerate position of the spawn loop. Users
  of the Web-Based JuPedSim editor (whose start areas are labelled
  "Start 1", "Start 2", …) had no way to map the index back to a
  specific area — both because the index was zero-based against a
  one-based UI and because it ignored the stable
  ``jps-distributions_N`` key. The id is now threaded through every
  log line and error in the legacy path (matching the journey-v2 path
  in ``_add_agents``, which already used ``dist_key``). Regression
  test exercises the legacy path explicitly by stripping
  ``journeys_v2`` from the fixture so the dispatcher routes to
  ``_initialize_with_fallback``. (#64)

## [0.6.2] — 2026-05-27

Documentation pass, quickstart bundle, and an editor-parity bugfix
in agent placement. No public API change.

### Fixed

- **Placement spacing matches the Web-Based JuPedSim editor**
  (#51, #59). `_get_max_agent_radius` previously inflated the
  placement spacing to `mean + 3·std` for Gaussian-radius
  distributions, rejecting packings the editor accepts. The
  spacing now uses the mean radius; sampled radii above the mean
  are handled by the simulator's dynamics phase. Concrete impact:
  scenarios with `radius_std > 0` that failed with
  `AgentNumberError` now place successfully.

### Added

- **Quickstart bundle** (#51, #57). `examples/assets/quickstart.zip`
  plus `examples/howtos/00_quickstart.ipynb` — load, run, plot, and
  clean up in a few cells against a tiny scenario shipped with the
  repo. No web-editor export needed for a first run.
- **`run → pedpy` cookbook** (#54).
  `examples/cookbook/run_to_pedpy.ipynb` walks the full pipeline
  from `run_scenario` to a Gaussian density heatmap using pedpy's
  native SQLite reader and `plot_profiles`.
- **CLI reference auto-generated from the parser** (#56) via
  `sphinx-argparse`. `_build_parser` renamed to `build_parser` so
  the directive can target it.
- **`[viz]` extras** for matplotlib-driven examples and `nbmake` in
  `[dev]` extras (#51).

### Docs

- New Sphinx pages: Concepts (object lifecycle, mutability,
  cleanup), Choosing-an-entrypoint (decision table), Troubleshooting
  (FAQ), CLI reference. Landing page reorganised with intro video,
  animated demo GIF (#55), and a "Where to next" panel pointing at
  the new pages.
- How-tos regrouped by goal in `howtos.rst` (no filename renames so
  external links stay valid).
- README refreshed: intro video link, animated GIF, Citation
  section, Contributing pointer, version bumped in the Roadmap.
- `CONTRIBUTING.md` added (dev install, local checks, docs build).
- Internal `api-design-cleanup.md` moved to `docs/dev/`.

### CI

- Full docs build (>30 min) restricted to tag pushes and manual
  dispatch; Pages now publishes on tagged releases only (#60).
  Every PR and main push runs a fast `notebook-smoke` job that
  executes the quickstart notebook end-to-end.

### Tests

- Regression test pinning the quickstart placement and full
  evacuation at the authored seed (#57).
- Audit + pinning tests for the documented safety multipliers in
  `simulation_init.py` (#58). Documents the rationale on 10
  constants; flags 3 as `(unclear — pending audit)` for follow-up.

### Open follow-ups

- `PedestrianDynamics/jupedsim-web-community#131` — which
  placement code path the editor's Run actually uses.
- `PedestrianDynamics/jupedsim-web-community#132` — editor
  Save-vs-Run geometry-scale mismatch surfaced while bundling the
  quickstart.

## [0.6.1] — 2026-05-27

### Docs

- README refreshed for 0.6: trimmed the Monte Carlo section (the
  workers / pickling / factory-sweeps detail is covered by how-tos
  04 / 09 / 10), removed the broken `set_model_type(v)` call from
  the sweep example (the method was removed in 0.5 — write the
  field directly), and replaced the 0.1 → 0.4 historical roadmap
  with a forward-looking list pointing at `CHANGELOG.md` for shipped
  history.
- Single-run example replaced with the `load_scenario` form (the
  raw `Scenario(raw=data_dict, ...)` snippet referenced a phantom
  `data_dict` variable and didn't run).

No code changes — patch release exists to publish the corrected
README on PyPI.

## [0.6.0] — 2026-05-27

Round-3 nice-to-haves on top of the 0.5 redesign — same five design
rules (simplicity, consistency, sensible defaults, mental models,
discoverability), smaller scope. See `docs/api-design-cleanup.md` for
the R3 rationale per item.

### Added

- **`Scenario.to_json()` + `save_scenario(scenario, path)`** (R3.2) —
  serialize a scenario as self-contained JSON so the
  build-mutate-run-persist loop closes. `to_json()` returns a string;
  `save_scenario` writes to disk (mirrors `load_scenario`,
  parallels `json.dumps`/`json.dump`).
- **`SweepResult.save(path)` + `SweepResult.load(path)`** (R3.1) —
  persist a sweep's axes, seeds, per-trial metrics and sqlite paths
  as JSON; reload metadata later without re-running. Trajectory
  sqlites stay where `output_dir` put them.
- **`SweepResult.__getitem__`** (R3.9) — `sweep[0]` / `sweep[-1]` /
  `sweep[a:b]` work consistently with `len(sweep)` and
  `for t in sweep`. Typed via `@overload`.
- **`remove_exit` accepts an int index** (R3.4) — parity with
  `remove_distribution` / `remove_zone` / `remove_stage`. The four
  resolvers now share one `_resolve_key` helper, so error messages
  stay uniform.
- **CLI passthrough** (R3.5) — `jps-scenarios run` forwards `--dt`,
  `--every-nth-frame`, and `--output-path` to the runner.
- **Four new how-to notebooks** under `examples/howtos/`:
  - `07_interactive_runner` — chunked `ScenarioRunner` with
    mid-run inspection and partial trajectory via pedpy.
  - `08_build_from_scratch` — author a `Scenario` in pure Python
    with `add_*` + `save_scenario`.
  - `09_sweep_save_load` — sweep persistence round-trip + slicing
    + the metrics-survive-cleanup behaviour.
  - `10_sweep_via_copy` — `Scenario.copy()` + `run_sweep_from_factory`
    for trial-shape variation that `axes`/`apply` can't express.

### Breaking changes

- **`add_*` / `remove_*` kwarg `id` renamed to `key`** (R3.12). The
  `id` name shadowed the builtin and read inconsistently across the
  add/remove pair. Callers passing `id=` by keyword must migrate:
  ```python
  # Before
  scenario.add_distribution(poly, id="src-A", number=20)
  scenario.remove_exit(id="exit-A")

  # After
  scenario.add_distribution(poly, key="src-A", number=20)
  scenario.remove_exit(key="exit-A")
  ```
  Positional calls (`scenario.remove_exit("exit-A")`) are unaffected.
- **`Trial.success` removed** (R3.6) — it was the only proxied
  result field; mixed shorthand. Read `trial.result.success` (and
  `trial.result.evacuation_time`, etc.) for a single canonical path.
- **`Scenario.copy(**overrides)` no longer accepts overrides** (R3.11).
  `copy()` only returns a deep clone now; copy-then-assign for
  field changes:
  ```python
  clone = base.copy()
  clone.seed = 99
  clone.max_simulation_time = 60
  ```
  Background: the previous `hasattr`-based override loop accepted
  methods and properties — `copy(plot=lambda: ...)` silently replaced
  the method. The new shape is harder to misuse.

### Deprecations

- The `v0` / `v0_std` / `v0_distribution` kwargs on
  `add_distribution` / `set_agent_params` remain accepted, still
  emit `DeprecationWarning`, and continue to map to
  `desired_speed` / `desired_speed_std` / `desired_speed_distribution`.
  The 0.5.0 changelog promised removal in 0.6 — that was premature;
  removal is deferred to a future release, matching the "future
  release" wording already in `runner.py`.

### Refactored (no public-API change)

- `set_agent_count` is now a thin fold over `set_agent_params` that
  also forces `distribution_mode="by_number"` (R3.3). Docstring
  leads with the side effect; for count-only changes call
  `set_agent_params(id, number=n)` directly.
- `_resolve_key`'s `kind` parameter is typed
  `Literal["Distribution", "Exit", "Zone", "Stage"]` so typos at the
  four call sites surface in Pyright.
- Package docstring rewritten (R3.8) — old text referenced the
  retired `backend/core/` mirror and a never-shipped
  `jupedsim.internal.scenarios` migration.

### Docs

- README: new "Mutating a scenario — copy first, then assign"
  subsection right after Single-run usage. Scenario is mutable in
  place; users want explicit guidance on when to `copy()`.
- `01_inspect_scenario` how-to: parallel callout before the
  log-verbosity section, so the footgun is seen before any setter
  is reached for.

## [0.5.0] — 2026-05-26

A scientist/power-user pass framed against five design rules
(simplicity, consistency, sensible defaults, mental models,
discoverability). See `docs/api-design-cleanup.md` for the full
per-item rationale.

### Added

- **`ScenarioRunner`** — interactive driver matching the imperative
  shape of `jupedsim.Simulation`. Step / inspect / mutate / continue.
  Context-manager friendly; `run_scenario` is now a thin wrapper.
  ```python
  with ScenarioRunner(scenario, seed=42) as runner:
      runner.run_until(10.0)
      print(runner.elapsed_time, runner.agent_count)
      runner.run_until()           # to completion
      result = runner.result()
  ```
- **Additive ops on loaded scenarios** — extend a scenario in pure
  Python without touching `raw`:
  ```python
  did = scenario.add_distribution(poly, number=20, desired_speed=1.4)
  eid = scenario.add_exit([(8, 0), (10, 0), (10, 10), (8, 10)])
  zid = scenario.add_zone(zone_poly, speed_factor=0.5)
  sid = scenario.add_stage(wait_poly, waiting_time=3.0)
  scenario.remove_distribution(did)
  ```
  Coordinates accept shapely `Polygon` or any iterable of `(x, y)`;
  polygons auto-close. IDs are auto-generated as
  `jps-{collection}_{n}` so round-trips with web exports stay clean.
- **`ScenarioResult.as_pedpy_trajectory()`** — adapter to
  `pedpy.TrajectoryData`, so analysis no longer requires rebuilding
  the dataframe + looking up the frame rate manually.
- **Configurable simulation params** on `run_scenario`:
  `dt`, `every_nth_frame`, `output_path` (the trajectory writer
  stride, simulation step, and output location are no longer
  hardcoded).
- **Useful `__repr__` + `_repr_html_`** on `Scenario` — one-line
  debug repr and a notebook-rendered table:
  ```
  Scenario(model='CollisionFreeSpeedModel', seed=42, agents≈25,
           exits=2, distributions=2, stages=1, zones=3)
  ```
- **`Scenario.max_simulation_time`** is now settable
  (`scenario.max_simulation_time = 60`), with positive-number
  validation.

### Breaking changes

- `Scenario.set_seed`, `Scenario.set_max_time`, `Scenario.set_model_type`
  are removed. Write the fields directly:
  ```python
  scenario.seed = 42
  scenario.max_simulation_time = 60
  scenario.model_type = "CollisionFreeSpeedModel"
  ```
- `set_agent_params` and `set_model_params` raise `TypeError` for
  unknown kwargs, with a difflib suggestion:
  ```
  set_agent_params() received unknown keyword arguments:
  'radius_dist' (did you mean 'radius_std'?). Accepted: [...]
  ```
- `run_until(target_time)` clamps `target_time` to
  `scenario.max_simulation_time`; callers can no longer drive the
  simulation past the configured horizon by accident.
- `ScenarioRunner.step` / `.run_until` / `.result` raise
  `RuntimeError` after `close()` instead of silently using a closed
  writer.

### Deprecation removals (none in 0.5)

The `v0` / `v0_std` / `v0_distribution` kwargs deprecated in 0.4 are
still accepted with `DeprecationWarning`. They'll be removed in 0.6.

### Migration

Replace:
```python
scenario.set_seed(42)
scenario.set_max_time(60)
scenario.set_model_type("SocialForceModel")
```
with direct attribute assignment:
```python
scenario.seed = 42
scenario.max_simulation_time = 60
scenario.model_type = "SocialForceModel"
```

For interactive simulations:
```python
# 0.4: one-shot only
result = run_scenario(scenario, seed=42)

# 0.5: also one-shot, plus the interactive option
with ScenarioRunner(scenario, seed=42) as runner:
    runner.run_until(10.0)
    # inspect / mutate ...
    runner.run_until()
    result = runner.result()
```

## [0.4.0] — 2026-05-26

A focused API-ergonomics pass. See `docs/api-design-cleanup.md` for the
full per-item rationale.

### Breaking changes

- `Scenario.copy(sim_params={...})` now raises `TypeError` if the
  replacement dict drops keys present in the original. Pass every
  original key (or mutate `clone.sim_params` after `copy()`) to keep
  the previous behavior.
- `Scenario.exits`, `.distributions`, `.stages`, `.zones` now return
  read-only views (`types.MappingProxyType`). Top-level assignment such
  as `scenario.exits["new"] = …` raises `TypeError`. Nested per-element
  edits and all setters are unaffected.
- `set_agent_params(..., v0=X, desired_speed=Y)` with `X != Y` now
  raises `TypeError`. Previously the conflict was resolved silently in
  favor of `desired_speed`.
- `ScenarioResult.frame_rate` and `.dt` raise `KeyError` when the
  underlying metrics dict is empty instead of silently returning
  hardcoded defaults (`10.0` / `0.01`). The default `run_scenario`
  output always populates them, so most callers see no change.

### Deprecated

- `set_agent_params` keyword arguments `v0`, `v0_std`, and
  `v0_distribution` emit `DeprecationWarning` and will be removed in a
  future release. Use the canonical `desired_speed`,
  `desired_speed_std`, and `desired_speed_distribution`. The
  distribution-params dict still mirrors `desired_speed*` onto the
  legacy `v0*` keys for one release so downstream consumers that read
  raw JSON exports keep working.

### Behavior changes

- `ScenarioResult.frame_rate` and `.dt` are now computed from
  `simulation.delta_time()` and the writer's `every_nth_frame`, not
  hardcoded. Today's defaults still resolve to `10.0` / `0.01`, but any
  future change to either input is reflected immediately.
- `load_scenario` now accepts a third input shape: a single
  self-contained JSON file (with `walkable_area_wkt` embedded). The
  CLI routes through it, so `jps-scenarios run` accepts JSON, ZIP, or
  directory paths uniformly.
- `load_scenario` rejects ambiguous scenario folders / archives (more
  than one `*.json` or `*.wkt`) instead of silently picking the first
  sorted match.
- Corrupt ZIP archives surface as `ValueError` (and exit-2 from the
  CLI) instead of an unhandled `zipfile.BadZipFile` traceback.
- `Scenario.copy(sim_params=...)` documents replacement-not-merge
  semantics explicitly in the docstring.

### Added

- `SweepResult.cleanup()` and `ScenarioResult.cleanup()` return the
  number of files actually removed (`int`).
- Internal helper `Scenario._synced_raw()` produces a mirrored `raw`
  dict on demand for serialization; the cached `walkable_polygon` is
  now wkt-keyed and self-invalidates on any update path.

### Refactored (no public-API change)

- `run_scenario`'s 470-line main loop is decomposed into per-tick
  helpers (`_spawn_flow_agents`, `_apply_premovement`,
  `_advance_direct_steering`, `_advance_path_following`) plus small
  companions. The loop body is now ~50 lines and the helpers are
  unit-testable. Trajectory output is byte-identical to 0.3.7.
- Setter validation extracted into shared helpers
  (`_ensure_positive_int`, `_ensure_in_half_open_range`,
  `_ensure_choice`, …). Error messages now include units (m, m/s).

### Migration

Replace:

```python
scenario.set_agent_params(
    0,
    v0=1.3,
    v0_std=0.2,
    v0_distribution="gaussian",
)
```

with:

```python
scenario.set_agent_params(
    0,
    desired_speed=1.3,
    desired_speed_std=0.2,
    desired_speed_distribution="gaussian",
)
```

For partial sim-param updates, mutate after `copy()` instead of
passing `sim_params=` to `copy()`:

```python
clone = base.copy()
clone.sim_params["max_simulation_time"] = 60
```

To detect ambiguous scenario folders early, ensure each scenario
directory or ZIP archive holds exactly one `*.json` and one `*.wkt`.

## [0.3.7] — prior

Previous releases are tracked in the git history.
