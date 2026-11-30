# Engine comparison: steered points against native targets

From commit `3776110` up to `80aea1b`, `run_scenario` had two engines,
chosen with an `engine` argument: `engine="old"`, which steered each agent
to a point in one region, and `engine="native"`, which routed agents to
JuPedSim 2.0 targets. We ran every v3 scenario of the repository on both;
the maintainer read this comparison before the native engine became the
only one (commit `d7259cd`).

All numbers below were measured while the library's fallback for
`neighbor_repulsion_anisotropy` of `CollisionFreeSpeedModel` was 0; it is
now JuPedSim's 0.5, so scenarios on that model that do not set the field
(all but `faster-is-slower`, which sets 0.5) give other numbers today.

## What we compared and how

- Commit `8ec57ba` with the comparison script of the commit after it
  (branch `feature/scenario-format-v3-regions`), JuPedSim
  2.0.0, Python 3.13.4, on an Apple M3 Pro (12 cores, 18 GiB, macOS 27.2),
  one run at a time. Two examples changed after that run (a larger start
  area in `waiting-stage-corridor`, another model in `faster-is-slower`);
  their rows and the numbers quoted for them are from a run at commit
  `e61990d` with the same script.
- Command: `.venv/bin/python scripts/compare_engines.py <output.json>`.
  The script needs both engines; it was removed when the native engine
  became the only one and is in git up to commit `80aea1b`.
- Scenarios: the v3 files git tracks under `tests/` and `examples/`,
  except `tests/format/invalid/`. The two scenarios that exist twice under
  `examples/` (`assets/` and `cookbook/scenario_files/`, same content) ran
  once. `tests/legacy_inputs/` holds old-format files, not v3 documents;
  most golden fixtures are converted from them.
- Seeds: the scenario's own seed and the three after it (seed, +1, +2, +3).
- Evacuation time is the simulated time at the end of the run; we give the
  mean and the range over the seeds whose run completed. "diff" is
  (native − old) / old of these means. A run that times out or fails at
  set-up is left out of the times and counted in the status column
  ("1 timeout", "1 failed"), so one clogged run cannot dominate a mean.
  Wall time is the mean of `run_scenario` over the runs that did not fail.
- Scenarios with arrivals or waiting times write every step to the
  trajectory (to time creations and waits); the others every tenth step.
  Both engines write the same frames.
- The raw results (82 kB) are not in git; they are kept locally, in a
  directory git ignores:
  `.superpowers/sdd/2026-11-29-scenario-format-plan-b-native-engine/engine-comparison/`
  (`full-step0.json` for the tables here: `full-followup.json` with the
  two changed examples replaced by `changed-wsc.json` and
  `changed-fis.json`; `changed-fis20.json` holds 20 seeds of the changed
  `faster-is-slower`; `full.json` and the 20-seed runs `fis20.json` and
  `wsc20.json` are from the first comparison).

What this set of scenarios cannot test: every scenario has exactly one
exit, none has a throughput limit and none has a closed route. The
intended differences in exit choice without a route, in the gate queue at
a throughput limit and in closed routes are not exercised here.

## Intended differences

The explanations below refer to these by number.

1. Routing: the old engine steers every agent to a point of its next target
   (the centroid or a random point inside); the native engine routes it to
   the target's area by floor field.
2. Without a route the old engine takes the exit nearest in a straight
   line, the native engine the exit with the lowest travel time.
3. Waiting: the native engine starts the wait when the agent enters the
   waypoint and sends it to a random point inside; the old engine starts
   it once the agent is near its point inside.
4. Throughput limit: the native engine queues agents first in, first out
   at a gate over the exit and removes an agent when it is let through;
   the old engine lets whichever agent asks first pass.
5. Arrivals: the native engine tries at most 8 positions per step for an
   arrival that is not strict; the old engine tries every position.
6. Seeding differs (run-local ids, one stream per purpose), so positions
   and sampled values differ agent by agent.
7. Per-agent model fields in profiles and closed routes exist only on the
   native engine.

## Both engines

| scenario | agents | created old / native | evacuated old / native | status old / native | evac. time old (s) | evac. time native (s) | diff | wall old (s) | wall native (s) |
|---|---|---|---|---|---|---|---|---|---|
| examples/assets/bottleneck-zone/scenario.json | 50 | 50 / 50 | 50 / 50 | completed / completed | 65.11 [62.21, 67.35] | 66.75 [65.31, 69.31] | +2.5% | 8.20 | 0.79 |
| examples/assets/waiting-stage-corridor/scenario.json | 6 | 6 / 6 | 6 / 6 | completed / completed | 20.92 [20.20, 21.42] | 20.93 [20.45, 21.40] | +0.0% | 0.33 | 0.14 |
| examples/cookbook/scenario_files/faster-is-slower/scenario.json | 30 | 30 / 30 | 30 / 30 | completed / completed | 38.66 [36.92, 40.75] | 43.30 [41.63, 44.33] | +12.0% | 1.96 | 0.16 |
| examples/cookbook/scenario_files/stage-routing-square-room/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 24.07 [23.83, 24.22] | 24.27 [23.07, 26.24] | +0.9% | 0.52 | 0.19 |
| tests/fixtures/corridor_simple.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.32 [15.91, 17.08] | 14.94 [14.66, 15.23] | -8.4% | 0.28 | 0.03 |
| tests/fixtures/four_start_areas/scenario.json | 40 | 40 / 40 | 40 / 40 | completed / completed | 24.77 [24.25, 25.05] | 25.04 [24.90, 25.30] | +1.1% | 0.32 | 0.07 |
| tests/fixtures/issue_15_narrow_exit.json | 1 | 1 / 1 | 1 / 1 | completed / completed | 19.99 [19.88, 20.10] | 20.09 [19.98, 20.13] | +0.5% | 0.08 | 0.07 |
| tests/format/valid/two_windows.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 82.81 [82.45, 83.49] | 82.77 [82.33, 83.55] | -0.0% | 0.77 | 0.50 |
| tests/format/valid/waiting_corridor.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 25.39 [23.86, 27.06] | 23.00 [21.06, 24.97] | -9.4% | 0.56 | 0.18 |
| tests/golden/fixtures/anticipationvelocitymodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.83 [16.35, 17.06] | 15.47 [14.77, 16.07] | -8.0% | 0.29 | 0.03 |
| tests/golden/fixtures/collisionfreespeedmodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.24 [15.92, 16.41] | 15.29 [14.66, 16.38] | -5.8% | 0.29 | 0.03 |
| tests/golden/fixtures/collisionfreespeedmodelv2/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.24 [15.92, 16.41] | 15.29 [14.66, 16.38] | -5.8% | 0.28 | 0.03 |
| tests/golden/fixtures/collisionfreespeedmodelv3/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.01 [15.52, 16.59] | 15.49 [15.04, 15.79] | -3.2% | 0.29 | 0.03 |
| tests/golden/fixtures/flow_near_capacity/scenario.json | 30 | 30 / 30 | 30 / 30 | completed / completed | 25.70 [24.41, 28.34] | 24.34 [22.92, 25.60] | -5.3% | 1.14 | 0.26 |
| tests/golden/fixtures/generalizedcentrifugalforcemodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 20.77 [18.73, 22.14] | 19.58 [17.51, 22.27] | -5.8% | 0.35 | 0.03 |
| tests/golden/fixtures/socialforcemodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 15.56 [15.23, 15.92] | 15.19 [15.06, 15.28] | -2.4% | 0.28 | 0.03 |
| tests/golden/fixtures/two_windows_initial/scenario.json | 13 | 13 / 13 | 13 / 13 | completed / completed | 82.83 [82.45, 83.27] | 82.97 [82.44, 83.79] | +0.2% | 0.89 | 0.52 |
| tests/golden/fixtures/warpdrivermodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.00 [15.55, 16.50] | 14.99 [14.75, 15.25] | -6.3% | 0.08 | 0.03 |

The golden fixtures `collisionfreespeedmodel` and `collisionfreespeedmodelv2`
give the same numbers on each engine. They differ only in the model class
(`CollisionFreeSpeedModelTordeux2016` and `CollisionFreeSpeedModel`), which
implement the same model and differ in where the repulsion parameters are
set.

In the first comparison native seed 45 of `waiting-stage-corridor`
failed at set-up; with the retry of the placement it sets up and
completes (see "Explained after a closer look"). With the current model all four runs of
`faster-is-slower` complete on both engines.

## Native only

The old engine refuses these scenarios.

| scenario | agents | created | evacuated | status | evac. time (s) | wall (s) | old engine says |
|---|---|---|---|---|---|---|---|
| tests/format/valid/staircase.json | 80 | 80 | 80 | completed | 231.29 [223.11, 235.85] | 5.58 | geometry: several regions and connectors are not supported yet |

In `staircase` all 30 arrivals of `office` were created on every seed; one
per run on three seeds came 0.02 s after its due time (two steps), the
others on time. From entering `desk` to leaving its hold point took
5.19–5.32 s on average per seed, against a declared wait of 5 s.

## Differences above 10 %

- **`faster-is-slower` (+12.0 % on four seeds).** With the model it had
  in the first comparison (`CollisionFreeSpeedModelTordeux2016`) the
  difference was +2.3 % over the runs that completed. With the current
  model (`CollisionFreeSpeedModel`, `neighbor_repulsion_anisotropy` 0.5)
  it is +12.0 % on the four seeds of the table, about +8 % on seeds
  42–49 and +6.4 % on seeds 42–61 (`changed-fis20.json`; 41.50 s against
  38.99 s, three old runs that time out left out). The difference is at
  the door: on seeds 42–49 the time from leaving the 0.75 m door to
  leaving by the exit is the same on both engines (9.5–10.0 s), but the
  flow through the door is lower on the native engine (0.92–1.11 agents/s,
  mean 0.99, against 0.99–1.16, mean 1.07 on the old engine), which
  accounts for the longer evacuation. Behind the door the native agents
  walk in a narrow lane (standard deviation of y in the corridor 0.15–0.21 m
  against 0.45–0.58 m on the old engine). This fits difference 1: the
  native engine routes every agent along the floor field to the exit
  area, the old engine steers each one at its own point of the 3 m wide
  exit, so they spread out behind the door. We did not measure whether the
  lane holds back the agent in the door; we only say the narrower lane
  fits the lower door flow. In the first comparison this scenario read
  +631 %, because the mean was taken over all four seeds including one
  native run that timed out at 1000 s; the clog is explained below.

## Below 10 %, with a consistent sign

Apart from `faster-is-slower`, no scenario differs by more than 10 %.
Two groups are close to it and have a consistent sign; we note what the data say about them.

- `waiting_corridor` (−9.4 %). On the native engine an agent's wait starts
  when it enters `desk`; on the old engine when it is near its point inside
  (difference 3). From entering `desk` to leaving the hold point took 4.99 s
  on average on the native engine (per seed 4.59–5.29 s) and 5.95 s on the
  old one (5.53–6.37 s), for a declared wait of 5 s. The old engine adds
  the walk into the 2 m × 3 m area to each wait, about 1 s; with ten agents
  through one desk this goes in the same direction as the old runs being
  2.4 s longer on average. We did not measure queueing at the desk. In the two example
  scenarios with smaller waiting areas the same measurement differs by
  less (`waiting-stage-corridor` old 5.20 s, native 4.76 s;
  `stage-routing-square-room` old 5.31 s, native 4.66 s) and so do the
  evacuation times (+0.0 %, +0.9 %). The measurement takes the last frame
  at which the agent moved less than 0.05 m over 0.5 s as its release, so
  it is good to about ±0.5 s per agent.
- The corridor scenarios (`corridor_simple` and the seven model fixtures,
  −2.4 % to −8.4 %) are all faster on the native engine. Here the agents
  of the native engine reach the exit spread wider across it: the standard
  deviation of their last recorded positions along the exit is
  1.24–1.41 m on the native engine and 0.98–1.13 m on the old one (mean
  per scenario). This fits difference 1: the old engine steers everyone at
  points of the exit, the native engine routes to its whole area. We have
  not measured congestion directly, so we only say the spread fits.

In other scenarios the spread goes the other way: `bottleneck-zone` 2.22 m
old, 0.42 m native (+2.5 %), `four_start_areas` 0.70 m and 0.40 m (+1.1 %),
`faster-is-slower` 0.76 m and 0.19 m (+12.0 %, see above), and `flow_near_capacity` 1.08 m and
0.94 m although it is 5.3 % faster on the native engine. The native engine
removes an agent where its path first meets the exit area, the old engine
walks it on to a point of the area (the exit of `bottleneck-zone` is
2 m × 10 m), so the last positions measure different things on the two
engines. The spread alone does not predict the sign of the difference.

Arrivals: `two_windows` and `two_windows_initial` created every arrival on
its due time on both engines (first at 0 s, last at 69 s). In
`flow_near_capacity`, where arrivals come close to what the start area can
take, a few were created more than one step late on both engines (old
0, 4, 2, 0 per seed, at most 0.26 s; native 3, 0, 0, 0, at most 0.20 s).
The native engine tries at most 8 positions per step for such an arrival
(difference 5); these counts do not show it falling behind the old engine.

## Explained after a closer look

- **`faster-is-slower`: a clog at the door.** What follows was measured
  with the model the scenario had in the first comparison,
  `CollisionFreeSpeedModelTordeux2016`. In the native run of seed 44
  the last agent leaves at 17.7 s and 24 of 30 agents stand in front of
  the 0.75 m door until the run ends at 1000 s; none moves more than
  0.01 m in its last 5 s. They form an arch at the door jambs in which
  every agent's admissible speed in the collision-free speed model is
  zero, so nobody moves again. The door is 2.5 body diameters wide
  (radius 0.15 m). This is a property of the model at this door, not of
  one engine: over seeds 42–241, capped at 120 s of simulated time, the
  old engine clogs on 4 of 200 seeds (110, 154, 229, 234) and the native
  engine on 3 of 200 (44, 173, 219). Both engines pass the same model and
  agent parameters to JuPedSim; they seed differently (difference 6), so
  the same seed number is not the same start on the two engines. With a
  0.85 m door neither engine clogs on 100 seeds. In the first comparison
  we read "1 of 20 seeds on the native engine, 0 of 20 on the old one" as
  a difference between the engines; at these rates that was sampling
  noise. With the current model (`CollisionFreeSpeedModel`,
  `neighbor_repulsion_anisotropy` 0.5) native seed 44 completes in 43.16 s,
  and over the same 200 seeds, capped at 120 s, the native engine clogs on
  1 seed (182) and the old engine on 6 (51, 55, 59, 65, 194, 231); the
  same order of rates as before, so we still read this as a property of the
  model at this door.

- **Start-area placement fails on some seeds, on both engines.** Both
  engines place the initial agents of a start area with the same call,
  one random try of JuPedSim's `distribute_by_number`, seeded differently
  (difference 6). When the area is tight a single try fails on about one
  seed in five. In `waiting-stage-corridor` as it was then (6 agents of
  radius 0.2 m in a 1.5 m × 1.2 m area) it failed on 43 of 200 seeds on the native engine
  and on 37 of 200 on the old one; the "5 of 20 against 2 of 20" of the
  first comparison was sampling noise. The native engine now tries up to
  five seeds derived from the first before it gives up; a seed that
  succeeds at the first try keeps its positions. If every try falls short,
  the set-up fails at the start area, by its v3 id, with how many of the
  agents could be placed. The old engine keeps its single try, so its
  set-ups still fail on such seeds. The example's start area is now
  1.8 m × 1.2 m; placement of its initial agents succeeds on 200 of 200
  seeds (42–241) on both engines.

## Unexplained

- **Held agents jitter at their hold point, on both engines.** While an agent waits at a
  hold point its position changes very little over 0.5 s, but it moves back
  and forth by a small distance every time step. The median of the per-step speed over the
  frames in which held agents stand still is 0.33–0.98 m/s on the native
  engine in `waiting_corridor` (old engine: 0.26–0.45 m/s) and
  0.46–0.66 m/s in `staircase`; in the two example scenarios it is
  0.14–0.23 m/s on the old engine and 0.15–0.47 m/s on the native one.
  On `waiting_corridor` seed 1 agent 1 alternates
  between two points 1.2 cm apart, one step each, which at dt = 0.01 s is
  its desired speed of 1.2 m/s. It does not change evacuation times, but a
  speed computed per frame from the trajectory reads these agents as
  walking, on either engine. In both `waiting_corridor` and the examples the
  native range lies higher than the old one but overlaps it; `staircase`
  has no old run to compare.
  We have no explanation for this jitter.

## Performance

The native engine is faster on every scenario. Over all runs of the
scenarios both engines run, native wall time over old wall time is 0.18
(sum of all runs); the median of the per-scenario ratios is 0.16, between
0.08 (`faster-is-slower`) and 0.90 (`issue_15_narrow_exit`, one agent). The
sum is dominated by `bottleneck-zone` (8.20 s old, 0.79 s native per run).
Before the two examples changed the sum was 0.26 and the median 0.22; one
native run of `faster-is-slower` that went on to 1000 s weighed in then.
Scenarios with arrivals or waits write every step to the trajectory, on
both engines the same frames; their ratios are 0.23–0.65.

None of these scenarios is large. For 500 agents on one floor (a
30 m × 20 m room, the agents in a 19 m × 18 m start area, a 4 m exit,
`CollisionFreeSpeedModel`, every tenth step written, seeds 42–44, at
commit `e61990d`) a run took 49.5–52.4 s on the old engine and 2.84–2.89 s
on the native one. The runs are not like for like: they simulate 98.7–101.0 s
on the old engine and 67.8 s on the native one, so per simulated second the
native engine is about 12 times faster. The shorter evacuation is not where
agents are removed: on seed 42 the flow across x = 28 m, 1.5 m before the
exit, is 5.65 agents/s on the old engine and 8.90 on the native one
(10–90 % of the agents), and already 7.59 against 11.62 across the edge of
the start area. Near the exit the native agents spread wider (standard
deviation of y beyond x = 25 m 2.45 m against 1.67 m), which fits
difference 1 as in the corridor scenarios. This scenario is not in the
tables above.

Measured after the comparison, at commit `ca81ef9` (thin target areas
widened, throughput limits met on average), native engine only, seed 42,
the same room and start area, 500 agents, the outflow over 10–90 % of
the agents:

| exit | evacuation | outflow |
|---|---|---|
| exit area 4 m × 1 m in the wall | 65.17 s | 9.28 agents/s (2.3 per metre) |
| exit area 4 m × 2 m in the wall | 67.13 s | 8.97 agents/s |
| 4 m door with a 2 m passage, exit area 0.5 m deep at its end | 101.91 s | 5.55 agents/s (1.39 per metre) |

The 4 m × 1 m exit on `main` before this change (`d5a3dcf`, steered
points, same JuPedSim) evacuates in 92.27 s at 6.20 agents/s. Making the
exit area deeper does not raise the flow, and a door with a passage
lowers it below `main`'s; we have not isolated why the open-room exit
lets more agents through than `main`, beyond the flow being higher
already upstream (see above).

Thin exit areas are now widened for JuPedSim (see the format page,
`exits`). Three scenarios of the tables have such an exit, and their
native means on the four seeds of the tables changed at that commit:
`faster-is-slower` (exit 0.3 m deep) 43.30 s to 41.43 s, +7.2 % against
the old engine's 38.66 s (on seeds 42–61 41.50 s to 41.11 s, +5.4 %
against 38.99 s); `waiting-stage-corridor` (0.5 m) 20.93 s to 20.42 s,
−2.4 % against 20.92 s; `issue_15_narrow_exit` (0.05 m, radius 0.08 m)
20.09 s to 19.28 s, −3.6 % against 19.99 s. The faster-is-slower figures
were run again at `4b26331` with the same results (seeds 42–45 41.92,
40.60, 41.86, 41.32 s; seeds 42–61 mean 41.11 s). Among the example
scenarios outside the tables, both exits of `Rimea-10` (0.4 m and 0.2 m
deep) are widened as well; its results were not compared.
