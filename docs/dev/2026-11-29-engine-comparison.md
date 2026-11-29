# Engine comparison: steered points against native targets

We ran every v3 scenario of the repository on both engines of
`run_scenario`: `engine="old"`, which steers each agent to a point in one
region, and `engine="native"`, which routes agents to JuPedSim 2.0 targets.
This is the comparison the maintainer reads before the native engine
becomes the only one.

## What we compared and how

- Commit `cdfd121` (branch `feature/scenario-format-v3-regions`), JuPedSim
  2.0.0, Python 3.13.4, on an Apple M3 Pro (12 cores, 18 GiB, macOS 27.2),
  one run at a time.
- Command: `.venv/bin/python scripts/compare_engines.py <output.json>`.
- Scenarios: the v3 files git tracks under `tests/` and `examples/`,
  except `tests/format/invalid/`. The two scenarios that exist twice under
  `examples/` (`assets/` and `cookbook/scenario_files/`, same content) ran
  once. `tests/legacy_inputs/` holds old-format files, not v3 documents;
  most golden fixtures are converted from them.
- Seeds: the scenario's own seed and the three after it (seed, +1, +2, +3).
- Evacuation time is the simulated time at the end of the run; we give the
  mean over the four seeds and the range. "diff" is (native − old) / old
  of the mean. Wall time is the mean of `run_scenario` over the four seeds.
  A run that fails at set-up is left out of the means and counted in the
  status column ("1 failed").
- Scenarios with arrivals or waiting times write every step to the
  trajectory (to time creations and waits); the others every tenth step.
  Both engines write the same frames.
- The raw results (82 kB) are not in git; they are kept locally, in a
  directory git ignores:
  `.superpowers/sdd/2026-11-29-scenario-format-plan-b-native-engine/engine-comparison/`
  (`full.json`, and the 20-seed runs `fis20.json` and `wsc20.json`).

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
| examples/assets/bottleneck-zone/scenario.json | 50 | 50 / 50 | 50 / 50 | completed / completed | 65.11 [62.21, 67.35] | 66.75 [65.31, 69.31] | +2.5% | 8.34 | 0.80 |
| examples/assets/waiting-stage-corridor/scenario.json | 6 | 6 / 6 | 6 / 6 | completed / completed/1 failed | 20.09 [19.08, 20.88] | 20.60 [20.49, 20.77] | +2.6% | 0.34 | 0.16 |
| examples/cookbook/scenario_files/faster-is-slower/scenario.json | 30 | 30 / 30 | 30 / 30/6 | completed / completed/timeout | 38.20 [37.60, 38.85] | 279.30 [36.53, 1000.00] | +631.1% | 1.97 | 1.34 |
| examples/cookbook/scenario_files/stage-routing-square-room/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 24.07 [23.83, 24.22] | 24.27 [23.07, 26.24] | +0.9% | 0.52 | 0.19 |
| tests/fixtures/corridor_simple.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.32 [15.91, 17.08] | 14.94 [14.66, 15.23] | -8.4% | 0.29 | 0.03 |
| tests/fixtures/four_start_areas/scenario.json | 40 | 40 / 40 | 40 / 40 | completed / completed | 24.77 [24.25, 25.05] | 25.04 [24.90, 25.30] | +1.1% | 0.33 | 0.07 |
| tests/fixtures/issue_15_narrow_exit.json | 1 | 1 / 1 | 1 / 1 | completed / completed | 19.99 [19.88, 20.10] | 20.09 [19.98, 20.13] | +0.5% | 0.08 | 0.07 |
| tests/format/valid/two_windows.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 82.81 [82.45, 83.49] | 82.77 [82.33, 83.55] | -0.0% | 0.78 | 0.51 |
| tests/format/valid/waiting_corridor.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 25.39 [23.86, 27.06] | 23.00 [21.06, 24.97] | -9.4% | 0.57 | 0.18 |
| tests/golden/fixtures/anticipationvelocitymodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.83 [16.35, 17.06] | 15.47 [14.77, 16.07] | -8.0% | 0.29 | 0.03 |
| tests/golden/fixtures/collisionfreespeedmodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.24 [15.92, 16.41] | 15.29 [14.66, 16.38] | -5.8% | 0.29 | 0.03 |
| tests/golden/fixtures/collisionfreespeedmodelv2/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.24 [15.92, 16.41] | 15.29 [14.66, 16.38] | -5.8% | 0.29 | 0.03 |
| tests/golden/fixtures/collisionfreespeedmodelv3/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.01 [15.52, 16.59] | 15.49 [15.04, 15.79] | -3.2% | 0.29 | 0.03 |
| tests/golden/fixtures/flow_near_capacity/scenario.json | 30 | 30 / 30 | 30 / 30 | completed / completed | 25.70 [24.41, 28.34] | 24.34 [22.92, 25.60] | -5.3% | 1.14 | 0.26 |
| tests/golden/fixtures/generalizedcentrifugalforcemodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 20.77 [18.73, 22.14] | 19.58 [17.51, 22.27] | -5.8% | 0.34 | 0.03 |
| tests/golden/fixtures/socialforcemodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 15.56 [15.23, 15.92] | 15.19 [15.06, 15.28] | -2.4% | 0.28 | 0.03 |
| tests/golden/fixtures/two_windows_initial/scenario.json | 13 | 13 / 13 | 13 / 13 | completed / completed | 82.83 [82.45, 83.27] | 82.97 [82.44, 83.79] | +0.2% | 0.87 | 0.52 |
| tests/golden/fixtures/warpdrivermodel/scenario.json | 10 | 10 / 10 | 10 / 10 | completed / completed | 16.00 [15.55, 16.50] | 14.99 [14.75, 15.25] | -6.3% | 0.08 | 0.03 |

The golden fixtures `collisionfreespeedmodel` and `collisionfreespeedmodelv2`
give the same numbers on each engine. They differ only in the model class
(`CollisionFreeSpeedModelTordeux2016` and `CollisionFreeSpeedModel`), which
implement the same model and differ in where the repulsion parameters are
set.

In `waiting-stage-corridor`, native seed 45 failed at set-up: 5 of the 6
agents of the start area could be placed. This is placement, not
simulation; see "Unexplained".

## Native only

The old engine refuses these scenarios.

| scenario | agents | created | evacuated | status | evac. time (s) | wall (s) | old engine says |
|---|---|---|---|---|---|---|---|
| tests/format/valid/staircase.json | 80 | 80 | 80 | completed | 231.29 [223.11, 235.85] | 5.70 | geometry: several regions and connectors are not supported yet |

In `staircase` all 30 arrivals of `office` were created on every seed; one
per run on three seeds came 0.02 s after its due time (two steps), the
others on time. From entering `desk` to leaving its hold point took
5.19–5.32 s on average per seed, against a declared wait of 5 s.

## Differences above 10 %

One scenario: `faster-is-slower` (+631 % on the mean of four seeds).

The difference is one run. On seed 44 the native engine ends in a timeout
at 1000 s with 6 of 30 agents out; the other three native seeds complete in
36.5–40.4 s, and without seed 44 the native mean is 39.07 s against 38.20 s
on the old engine (+2.3 %). In that run the last agent leaves at 17.7 s
and the run still has 6 of 30 out at 1000 s. A rerun of the same seed
capped at 120 s shows the 24 left in front of the 0.75 m door of the room,
the first of them at (−0.14, 0.28), (−0.14, −0.29) and (−0.23, 0.00); none
moves more than 0.01 m in its last 5 s. That is an arch at the door that
the model does not resolve. One of the three sits on the axis of the door
(y = 0.00); a single agent on a line of symmetry in front of an obstacle is
a known way for JuPedSim to deadlock. We note this as an observation, not
as the explanation. To see how often it happens we ran the scenario on 20 seeds
(42–61, `--only faster-is-slower --seeds 20`): the native engine clogs on
seed 44 only, the old engine on none; the 19 native runs that complete take
40.11 s on average against 37.91 s for the 20 old runs (+5.8 %).

We do not have an explanation backed by a measurement for why the clog
forms on the native engine and not on the old one, so this scenario is
listed under "Unexplained". Both engines run the same model
(`CollisionFreeSpeedModelTordeux2016`, radius 0.15 m) to the same door; the
start positions differ by seed (difference 6), and the native engine
approaches the door by the floor field rather than steering at a point
(difference 1). Either could make the arch possible; neither is shown by
the data.

## Below 10 %, with a consistent sign

No other scenario differs by more than 10 %. Two groups are close to it
and have a consistent sign; we note what the data say about them.

- `waiting_corridor` (−9.4 %). On the native engine an agent's wait starts
  when it enters `desk`; on the old engine when it is near its point inside
  (difference 3). From entering `desk` to leaving the hold point took 4.99 s
  on average on the native engine (per seed 4.59–5.29 s) and 5.95 s on the
  old one (5.53–6.37 s), for a declared wait of 5 s. The old engine adds
  the walk into the 2 m × 3 m area to each wait, about 1 s; with ten agents
  through one desk this goes in the same direction as the old runs being
  2.4 s longer on average. We did not measure queueing at the desk. In the two example
  scenarios with smaller waiting areas the same measurement differs by
  less (`waiting-stage-corridor` old 4.98 s, native 5.22 s;
  `stage-routing-square-room` old 5.31 s, native 4.66 s) and so do the
  evacuation times (+2.6 %, +0.9 %). The measurement takes the last frame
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
`faster-is-slower` 0.78 m and 0.22 m, and `flow_near_capacity` 1.08 m and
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

## Unexplained

- **`faster-is-slower`, native, seed 44: clog at the door.** Timeout at
  1000 s with 6 of 30 agents out, the rest standing still in front of the
  door from 17.7 s on (details above). 1 of 20 seeds on the native engine,
  0 of 20 on the old one. This may be a deadlock the model can reach with
  any engine, met here by one seed; we have not shown that. It is the one
  result of this comparison the maintainer should look at before the
  switch.
- **Held agents jitter at their hold point, on both engines.** While an agent waits at a
  hold point its position changes very little over 0.5 s, but it moves back
  and forth by a small distance every time step. The median of the per-step speed over the
  frames in which held agents stand still is 0.33–0.98 m/s on the native
  engine in `waiting_corridor` (old engine: 0.26–0.45 m/s) and
  0.46–0.66 m/s in `staircase`; in the two example scenarios both engines
  show 0.11–0.28 m/s. On `waiting_corridor` seed 1 agent 1 alternates
  between two points 1.2 cm apart, one step each, which at dt = 0.01 s is
  its desired speed of 1.2 m/s. It does not change evacuation times, but a
  speed computed per frame from the trajectory reads these agents as
  walking, on either engine. The native engine was clearly higher only on
  seed 1 of `waiting_corridor`; `staircase` has no old run to compare.
- **Start-area placement fails on some seeds, on both engines.** In
  `waiting-stage-corridor` (6 agents in a 1.5 m × 1.2 m area) placing the
  agents fails on 5 of 20 seeds on the native engine (45, 47, 48, 52, 61)
  and on 2 of 20 on the old engine (47, 52). The placement routine is the
  same; the seeds it gets differ (difference 6). The native engine passes
  JuPedSim's `AgentNumberError: Only 5 of 6 could be placed` through as it
  is, without naming the start area by its v3 id; the old engine names it.

## Performance

The native engine is faster on every scenario. Over all runs of the
scenarios both engines run, native wall time over old wall time is 0.25
(sum of all runs); the median of the per-scenario ratios is 0.22, between
0.09 (`socialforcemodel`) and 0.92 (`issue_15_narrow_exit`, one agent). The
sum is dominated by `bottleneck-zone` (8.34 s old, 0.80 s native per run).
Scenarios with arrivals or waits write every step to the trajectory, on
both engines the same frames; their ratios are 0.23–0.66.
