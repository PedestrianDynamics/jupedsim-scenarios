# Scenario file format for JuPedSim 2.0

Status: approved for implementation planning, 2026-11-29.

Decided 2026-11-30: stays a separate package; schema id moved.

Lines marked **(decided)** were settled in discussion. Lines marked
**(proposal)** are the author's call and open to correction.

## Why

Today the scenario file is a private export of the web app. Its format is
whatever the loader in this library happens to read: no schema, no
reference page, 1.4 vocabulary, editor state mixed in, and one flat
walkable polygon.

The library, a separate package built on JuPedSim, reads this file
and has to stand behind it. JuPedSim 2.0 geometry is no longer flat: it
consists of regions at different heights joined by connectors, and every
position is a location (a point plus its region). The current format
cannot describe that.

## How the file is used (decided)

1. People build a scenario in the web app.
2. They simulate in the app, or download the scenario and run it with
   JuPedSim, typically as a parameter sweep.

So the file is written by the app and read by the library. Nobody is
expected to write it by hand. Changes for a sweep go through the Python
API.

## Goals

- One documented, versioned format with a schema.
- Describes JuPedSim 2.0 geometry: several regions, heights, connectors.
- A downloaded scenario gives the same run as in the app.
- Uses JuPedSim 2.0 vocabulary.

## Non-goals

- Loading files of the old format in JuPedSim. **(decided)** The app gets
  a one-off import that reads old scenarios and writes the new format,
  built after the format is done.
- A format that is pleasant to write by hand.
- OBJ or IFC as scenario geometry. **(decided)** They stay import formats
  of the app; the scenario file holds the result of the import.
- New route behaviour. A route stays an ordered list of targets, chosen
  by weight when an agent is created **(decided)**. Round-robin and
  least-targeted transitions enter the format when the runner
  implements them.
- Repetitions and seed lists. One scenario describes one run with one
  seed; repetitions belong to the sweep **(decided)**.

## Anti-goals

- A format that promises features the scenarios module does not
  implement.
- Two ways to write the same thing (today: `coordinates` next to
  `shape` / `center` / `radius`; `journeys` next to `journeys_v2`).
- JuPedSim depending on editor state to run a scenario.

## Constraints

- JuPedSim 2.0 geometry is: regions (2D polygon with holes, height as
  float, optional name) and connectors (one edge of each of two regions;
  a connector cannot be connected again).
- A target (exit or waypoint) is a list of (area, region) pairs. Areas
  may lie in different regions. An area is a polygon without holes, and
  only the part inside its region counts.
- A location cannot be built from coordinates alone; it comes from
  `region.at(x, y)`.
- JuPedSim 2.0 has no native waiting time, throughput throttling, speed
  zone, pre-movement time or flow spawning. The scenarios module
  implements them in Python.
- The HDF5 trajectory stores region and z per agent and frame.

## Approaches considered

**A. One clean new format, no backward loading. (chosen)**
The library reads only the new format. The app exports it and gets an
importer for old scenarios. Costs one coordinated change in app and
library; gives a format without legacy.

**B. Versioned format, loader accepts old and new for a while.**
Smoother for users with downloaded zips, but JuPedSim would ship
converters for a format it never published, and the legacy keys stay
alive in the code. Rejected: we are free to clean up, and conversion
belongs in the app.

**C. Keep the current file, add a geometry section only.**
Smallest change, but freezes 1.4 vocabulary, mixed conventions and the
duplicate keys into JuPedSim. Rejected for the same reason.

## The format

One JSON file, `scenario.json`, that runs on its own **(decided)**. The
separate `geometry.wkt` goes away **(decided)**. A zip may carry the
same file plus editor assets such as a background image; the library reads
only the JSON **(decided)**.

Conventions **(proposal)**: all keys in snake_case; lengths in metres,
times in seconds, speeds in m/s; outlines as coordinate arrays
`[[x, y], ...]`, not WKT strings **(decided)**; ids are strings chosen by
the writer.

Ids share two namespaces **(decided)**:

- **Regions:** floors and connectors together, because both are named by
  `region`.
- **Targets:** exits and waypoints together, because a route names both
  in one list.

Within a namespace an id is unique; the loader rejects a clash.

### Reference example

The geometry is JuPedSim's own staircase example
(`examples/example_3d.py` at `134e89c9`): two floors, a stairwell hole,
a landing and two stair runs. Each connector edge is an edge of a
boundary or a hole, as JuPedSim requires. The point `(8, 9)` splits the
stairwell side so each run has an edge of its own.

```json
{
  "format_version": 3,

  "geometry": {
    "regions": [
      {"id": "ground", "height": 0.0,
       "boundary": [[0,0],[20,0],[20,20],[0,20]],
       "holes": [[[8,6],[14,6],[14,12],[8,12],[8,9]]]},
      {"id": "upper", "height": 3.0,
       "boundary": [[0,0],[20,0],[20,20],[0,20]],
       "holes": [[[8,6],[14,6],[14,12],[8,12],[8,9]]]},
      {"id": "landing", "height": 1.5,
       "boundary": [[13,6],[14,6],[14,12],[13,12],[13,9]], "holes": []}
    ],
    "connectors": [
      {"id": "stair_lower",
       "from": "ground",  "from_edge": [[8,6],[8,9]],
       "to": "landing",   "to_edge":   [[13,6],[13,9]]},
      {"id": "stair_upper",
       "from": "landing", "from_edge": [[13,9],[13,12]],
       "to": "upper",     "to_edge":   [[8,9],[8,12]]}
    ]
  },

  "simulation": {"seed": 42, "dt": 0.01, "max_time": 300.0},

  "model": {
    "type": "CollisionFreeSpeedModel",
    "parameters": {},
    "agent_defaults": {"time_gap": 1.0}
  },

  "agent_profiles": {
    "adult": {
      "radius": {"distribution": "constant", "mean": 0.2},
      "desired_speed": {"distribution": "gaussian", "mean": 1.34, "std": 0.26}
    }
  },

  "exits": {
    "street": {"areas": [{"region": "ground",
                          "boundary": [[0,9],[1,9],[1,11],[0,11]]}]}
  },

  "waypoints": {
    "desk": {
      "areas": [{"region": "upper",
                 "boundary": [[16,9],[18,9],[18,11],[16,11]]}],
      "waiting_time": {"distribution": "constant", "mean": 5.0}
    }
  },

  "zones": {
    "slow_on_stair": {"region": "stair_lower", "speed_factor": 0.6}
  },

  "start_areas": {
    "office": {
      "region": "upper",
      "boundary": [[1,14],[6,14],[6,19],[1,19]],
      "profiles": [{"profile": "adult", "share": 1.0}],
      "initial": {"number": 50},
      "arrivals": [
        {"start": 0.0,  "end": 30.0, "number": 15},
        {"start": 90.0, "end": 120.0, "number": 15}
      ],
      "premovement": {"distribution": "gamma", "a": 2.0, "b": 15.0},
      "routes": [{"route": "via_desk", "weight": 1.0}]
    }
  },

  "routes": {
    "via_desk": {"targets": ["desk", "street"]}
  },

  "editor": {}
}
```

This run contains 80 agents: 50 at the start and 15 in each window.

### Geometry

- `height` is a float in metres, not an integer level **(decided)**. A
  level index could not express a mezzanine or a landing.
- Connectors mirror `GeometryBuilder.connect_regions`. Each edge must be
  an edge of its region's boundary or of one of its holes; the loader
  reports JuPedSim's error with the connector id.
- A connector is a region of its own **(decided)**. Anything that names
  a `region` may name a connector, for example a zone that slows agents
  on a stair.
- Region and connector ids become the JuPedSim region names.

### Locations

- Any point in the file is `{"region": ..., "x": ..., "y": ...}`
  **(decided)**. `z` is never stored; it follows from the region.

### Targets

- Exits and waypoints hold a list `areas`, each with its region
  **(decided)**, mirroring `jps.Exit` and `jps.Waypoint`. An area is a
  polygon without holes; only the part inside its region counts.
- All areas of one target go to one native JuPedSim target, and the
  floor field guides the agent by travel time **(decided)**. The library
  does not pick an area itself.
- A circular waypoint is stored as its polygon only **(proposal)**. The
  circle's centre and radius are editor state.
- A waypoint has at most one behaviour: a waiting time or a throughput
  limit **(decided)**, as today. The validator rejects both together.
- `max_throughput` is in agents per second and applies per target,
  shared across all its areas **(decided)**. Two areas of an exit capped
  at 2 agents/s admit 2 agents/s in total. Doors that are metered
  independently are separate targets.
- A waypoint has no `speed_factor` **(proposal)**. Slowing agents in an
  area is a zone.

### Start areas

- `start_areas` replaces `distributions` **(decided)**.
- One region each **(decided)**. Spawning on two levels is two entries.
- **Initial population and arrivals are separate (decided).** `initial`
  is the population at time zero, as `{"number": 50}` or
  `{"density": 2.0}` (agents per square metre). `arrivals` is a list of
  windows, each with its own `number`. Both are optional; a start area
  needs at least one. The total is their sum.
- A density counts against the walkable part of the start polygon in its
  region, holes excluded; on a connector, against its horizontal
  projection **(decided)**. The count is `round(density × area)` with
  ties to even, as in JuPedSim's density helper. Radius and wall
  clearance apply when the agents are placed.
- A window is half-open, `[start, end)`. Inside it, arrivals are evenly
  spaced, the first at `start`; outside every window there are none
  **(decided)**. Five agents in `[0, 5)` and five in `[65, 70)` are
  created at 0, 1, 2, 3, 4 s and 65, 66, 67, 68, 69 s when nothing blocks
  the start area. Today the runner spreads the summed
  count over the span from the first start to the last end: two windows
  of five agents at 0-5 s and 65-70 s give one arrival every 7 s, also
  during the minute between them (measured on `16212ea`). The new
  loader must not inherit that.
- `strict` on a window keeps today's `strict_spawning` meaning
  **(proposal)**.

### Pre-movement

```json
"premovement": {"distribution": "gamma", "a": 2.0, "b": 15.0, "seed": null}
```

- `a` and `b` are always written; the presets per distribution family
  are an editor convenience, not part of the file. `seed` is optional;
  without it the scenario seed decides.
- It applies to initial agents and to arrivals **(decided)**. The clock
  of an initial agent starts at time zero; the clock of an arrival
  starts when it is created.
- Known gap: the sampler is imported from a
  `utils.premovement_distributions` module that exists only in the web
  app, so a downloaded scenario with pre-movement fails outside the app
  today. The sampler moves into the scenarios module.

### Zones

- One region (floor or connector) and a `speed_factor`. `boundary` is
  optional; without it the zone covers the whole region **(decided)**.

### Routes

- `routes` replaces `journeys_v2`; `targets` replaces `sequence`; a start
  area's `routes` replaces `journey_weights` **(decided)**. The route is
  drawn by weight when the agent is created.
- `routes` on a start area is optional. Without it, each agent heads for
  the reachable exit with the lowest travel time from where it is
  created **(decided)**, using JuPedSim's travel-time field. Straight-line
  distance is wrong across levels: an exit directly overhead can be a
  long walk away.
- A waypoint is used only if a route names it. The old fallback that
  chained waypoints in file order is not part of the format.
- A route may be closed, that is, not end in an exit. Such a run ends at
  `max_time` **(decided)**; a scenario therefore needs no exit.
- Colour and display name of a route are editor state.

### Agent profiles

- Profiles are defined once under `agent_profiles` **(decided)**. A start
  area lists the profiles it mixes with their shares. This is how the
  library already resolves populations.
- A profile holds radius, desired speed and any per-agent model field.
  Fields a profile leaves out come from `model.agent_defaults`
  **(proposal)**. This replaces the flat settings plus
  `agent_parameter_overrides`.
- A profile field is a distribution with `distribution` (`constant` or
  `gaussian`), `mean` and, for a Gaussian, `std`; all three are required
  where they apply **(decided)**. There are no bounds keys (`min`, `max`,
  `a`, `b`): the library would ignore them. A waiting time has the same
  keys, but its `std` is optional with default 0.
- *Decided during implementation:* a constant value or Gaussian mean of a
  per-agent model field must lie in the model's range (error at set-up
  with the field's path), and Gaussian draws are clipped to that range,
  each field on its own, so that a single field does not fail at random.
  The GCFM pair `b_min`/`b_max` is compared by its means only; two
  gaussians whose ranges overlap can still fail when an agent is created.

### Model

- `model.type` uses the JuPedSim 2.0 class name **(proposal)**:
  `CollisionFreeSpeedModelTordeux2016`, `CollisionFreeSpeedModel`,
  `MotivationCollisionFreeSpeedModel`, `GeneralizedCentrifugalForceModel`,
  `SocialForceModel`, `AnticipationVelocityModel`, `WarpDriverModel`.
- `model.parameters` holds only the parameters of that model, without the
  `gcfm_` / `sfm_` / `v2_` / `wd_` prefixes **(proposal)**.
- `model.parameters` holds the model-level parameters and
  `model.agent_defaults` the per-agent fields, each in its own section
  only **(decided)**. A name in the other section is rejected with a
  message naming the right one, so a value cannot be written two ways.

### Features implemented by the scenarios module

Kept in the format **(decided)**, because app and download must give the
same run: waiting time, throughput limit, speed zones, pre-movement time,
arrivals, agent profiles.

Each is one optional key, absent when unused **(proposal)**. The paired
`use_x` / `x_value` flags go away.

### Editor state

- One top-level `editor` object **(decided)**. The library ignores it and
  preserves it on save. The app may put anything there: UI state,
  colours, display names, circle definitions, original import source.

## Schema

The format has a schema **(decided)**.

- A JSON Schema file ships with the package and is the written contract.
  Its `$id` is `https://scenarios.jupedsim.org/schemas/scenario/v3.json`
  **(decided 2026-11-30)**. The schema lives in this repository; the
  documentation build publishes the same file that ships in the package
  at that address and keeps v3 available when v4 appears.
- The loader validates in Python and reports errors by path
  (`start_areas.office.initial.number: must be positive`). It does not
  depend on a JSON Schema library at run time **(proposal)**.
- Tests keep the two in step: every fixture validates against the schema
  and loads; a set of deliberately broken files is rejected by both.
- The app validates its exports against the same schema in its tests.
- The schema cannot express cross-references. The loader checks them:
  ids unique per namespace, every `region`, `route`, `profile` and
  target reference resolves, every area lies in its region.
- Unknown keys outside `editor` are an error **(proposal)**.
- `format_version` is an integer. A file with another version is
  rejected with a message naming the version the loader reads.
- Required **(proposal)**: `format_version`, `geometry` with at least one
  region, `simulation.seed`, `simulation.dt`, `simulation.max_time`,
  `model.type`, at least one start area. Every other key is optional
  with the default stated in the reference page.

## Output

`ScenarioResult.trajectory_dataframe()` returns `frame, id, x, y` today.
With several regions it also returns the region id and `z`
**(proposal)**, otherwise levels cannot be told apart.

*Decided during implementation:* the table always has the columns
`frame, id, x, y, z, region`, also for one region, so code that reads it
does not depend on the number of regions. Agent ids are run-local,
1..N in creation order, because JuPedSim's ids count per process and
made the table of a run depend on what ran before in the process.

## Python API

Renamed to match the file **(decided)**: `Scenario.start_areas`,
`add_start_area()`, `remove_start_area()`, `list_start_areas()`, and
`start_area_id` in the setters. Someone changing a scenario for a sweep
sees the names they saw in the file. No aliases, as for routes and
waypoints.

`set_flow_schedule()` becomes `set_arrivals()` **(decided)**.

## What the app's importer must preserve

The importer reads an old scenario and writes the new format. A file
that validates can still run differently, so these are requirements:

1. **Implied routes.** An old scenario without routes sends every agent
   through each waypoint that carries behaviour, in file order, then to
   the exit nearest its spawn position. Written without `routes`, that
   scenario would lose its waits. The importer writes the implied route
   explicitly. Where the old exit choice depended on each agent's spawn
   position, any conversion to fixed route weights is flagged as
   approximate: matching the overall split can still send individual
   agents to different doors.
2. **Percentage populations.** Old `percentage` is a share of the
   estimated packing capacity of the area. The importer writes the
   resulting count explicitly, so the population of the imported
   configuration is unchanged. For a source that used flow spawning the
   count goes into `arrivals`; only its initial occupants go into
   `initial.number`.
3. **Arrivals.** A single old window becomes one `arrivals` entry. An
   old multi-window schedule is flagged: its windows were never honoured
   at run time, so the imported scenario will run differently, and
   correctly.
4. **Slowing waypoints** become a zone plus a plain waypoint.
5. **Model names** map to the 2.0 class names; prefixed parameters lose
   their prefix.
6. **Circles** keep their polygon; centre and radius move to `editor`.

Everything the importer could not carry over faithfully is listed to
the user at import time.

## Acceptance

Three scenarios decide whether the format is done **(decided)**:

1. The waiting corridor, imported from an old export.
2. A source with two arrival windows a minute apart.
3. The two-floor staircase above.

Each runs in the app and from the downloaded file, with the same
JuPedSim build and seed. Compared: the wait at the waypoint, the actual
arrival times, and the sequence of regions each agent crosses. A
schema-valid file can hide differences in all three.

## Order of work (proposal)

Status 2026-11-30: steps 1 to 3 are done in the library (branch
`feature/scenario-format-v3-regions`); acceptance scenarios 2 and 3 pass
in the library. Steps 4 and 5 (the app) are open, so acceptance
scenario 1 and the comparison of app and download are not done yet.

1. Schema file and reference page; the three acceptance scenarios
   written by hand in the new format.
2. Library, single region: loader, validator, renamed `Scenario` API,
   arrivals per window, pre-movement sampler, fixtures and example
   assets converted. Acceptance scenario 2 passes.
3. Library, several regions: connectors, native targets with several
   areas, exit choice by travel time, region and `z` in the trajectory
   DataFrame. Acceptance scenario 3 passes.
4. App: export the new format; importer for old scenarios. Acceptance
   scenario 1 passes.
5. App: editing of levels and connectors. Separate project, own spec.

Steps 2, 3 and 4 are developed separately and released together as v3
**(decided)**. A single-floor file can already ask for what step 3
supplies: the exit with the lowest travel time matters when a wall
separates an agent from a nearby exit, and two areas of one target can
lie on the same floor.

Step 3 changes how agents are routed. Today the library creates no
JuPedSim targets. It picks a point inside the next waypoint or exit in
Python, chooses the exit by straight-line distance, and steers the agent
there with `reroute(steer_to=...)`; JuPedSim then walks the shortest
path to that point, without a floor field. Targets with several areas
and exit choice by travel time need JuPedSim targets, whose floor fields
provide the travel time, so step 3 registers every exit and waypoint as
a native target and routes agents to targets, not to points.

*Decided during implementation:* at an exit with a throughput limit a
gate over the exit's areas queues the agents, and an agent the gate lets
through is removed at once instead of walking on into the exit. Walking
on made the spacing of removals depend on how far the crowd had pushed
a queued agent out of the area (2.31 s gaps for a 2.0 s limit on 14 of
31 seeds). A removed agent can disappear up to about 0.3 m before the
exit area in a playback.

## Open questions

None. The three questions of the second draft (throughput scope, density
area, schema URL) are decided above.
