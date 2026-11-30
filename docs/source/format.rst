====================
Scenario file format
====================

A scenario is one JSON file, ``scenario.json``, in format version 3.
The web editor writes it and :py:func:`~jupedsim_scenarios.load_scenario`
reads it, alone, from a directory or from a ZIP archive. This page
describes every key of that file, for a reader who has one open.

The file is not meant to be written by hand. To change a scenario for a
sweep, use the :py:class:`~jupedsim_scenarios.Scenario` methods or edit
``scenario.raw``, the document itself.

.. contents:: On this page
   :local:
   :depth: 1

Conventions
===========

- Keys are in snake_case.
- Lengths are in metres, times in seconds, speeds in m/s, densities in
  agents per square metre, throughputs in agents per second.
- An outline is an array of points ``[[x, y], ...]`` with at least three
  points. The first point need not be repeated at the end.
- Ids are strings chosen by the writer. They are the keys of the
  sections (``exits``, ``start_areas``, ...) or the ``id`` field of
  regions and connectors.
- Unknown keys are an error everywhere except inside ``editor``.
- Numbers are finite: ``NaN`` and ``Infinity`` are rejected.
- Ids and order are part of the scenario. The random draws of a start
  area are seeded from the scenario seed and its id, so renaming a start
  area changes its agents. Agents are numbered in the order they are
  created: the initial agents start area by start area, then the
  arrivals as they come. Waiting times are drawn per agent number, so
  reordering start areas can change the run too.

Top-level keys
==============

.. list-table::
   :header-rows: 1
   :widths: 22 12 66

   * - Key
     - Required
     - Content
   * - ``format_version``
     - yes
     - The integer ``3``.
   * - ``geometry``
     - yes
     - Regions and connectors.
   * - ``simulation``
     - yes
     - Seed, time step and time limit.
   * - ``model``
     - yes
     - The pedestrian model and its parameters.
   * - ``agent_profiles``
     - no
     - Kinds of agents, referenced by start areas.
   * - ``exits``
     - no
     - Targets where agents leave the simulation.
   * - ``waypoints``
     - no
     - Targets agents pass through, with a waiting time or a throughput
       limit.
   * - ``zones``
     - no
     - Areas that scale the agents' speed.
   * - ``start_areas``
     - yes
     - Where agents are created, at least one entry.
   * - ``routes``
     - no
     - Ordered lists of targets.
   * - ``editor``
     - no
     - State of the web editor. The library ignores it.

``format_version``
==================

An integer. The library reads version ``3`` only. A file with another
version is rejected with a message that names the version the library
reads. A file without ``format_version`` that has the old top-level keys
(``distributions``, ``journeys_v2``, ``journeys`` or ``checkpoints``) is
rejected with a message that points to the web app; see
:ref:`format-old-files`.

``geometry``
============

The walkable space: regions at different heights joined by connectors.

``regions`` (required, at least one) is an array of objects:

.. list-table::
   :header-rows: 1
   :widths: 18 18 12 52

   * - Field
     - Type
     - Required
     - Meaning
   * - ``id``
     - string
     - yes
     - Region id. It becomes the JuPedSim region name.
   * - ``name``
     - string
     - no
     - Display name.
   * - ``height``
     - number (m)
     - yes
     - Height of the region. A float, so a landing or a mezzanine can
       lie between two floors.
   * - ``boundary``
     - outline
     - yes
     - Outer boundary of the walkable area.
   * - ``holes``
     - array of outlines
     - no, default ``[]``
     - Obstacles and walls inside the boundary.

Boundary and holes together must form a valid polygon.

``connectors`` (optional, default ``[]``) joins two regions, for example
by a stair. Each connector is an object:

.. list-table::
   :header-rows: 1
   :widths: 18 18 12 52

   * - Field
     - Type
     - Required
     - Meaning
   * - ``id``
     - string
     - yes
     - Connector id.
   * - ``from``
     - region id
     - yes
     - The first region. It must be a region, not a connector.
   * - ``from_edge``
     - two points
     - yes
     - An edge of the boundary or of a hole of ``from``.
   * - ``to``
     - region id
     - yes
     - The second region.
   * - ``to_edge``
     - two points
     - yes
     - An edge of the boundary or of a hole of ``to``.

A connector is a region of its own: anything that names a ``region`` may
name a connector, for example a zone that slows agents on a stair.

``simulation``
==============

All three fields are required.

.. list-table::
   :header-rows: 1
   :widths: 18 22 60

   * - Field
     - Type
     - Meaning
   * - ``seed``
     - integer, 0 to 2147483647 (2\ :sup:`31` − 1)
     - Seed of the run. ``run_scenario(scenario, seed=...)`` overrides it.
   * - ``dt``
     - number (s), positive
     - Time step.
   * - ``max_time``
     - number (s), positive
     - The run stops at this time if agents remain.

``model``
=========

.. list-table::
   :header-rows: 1
   :widths: 18 22 12 48

   * - Field
     - Type
     - Required
     - Meaning
   * - ``type``
     - string
     - yes
     - The JuPedSim 2.0 class name of the model, see below.
   * - ``parameters``
     - object of numbers
     - no
     - Model-level parameters.
   * - ``agent_defaults``
     - object of numbers
     - no
     - Per-agent fields that apply to every agent, and the ``radius`` and
       ``desired_speed`` used where a profile leaves them out. A
       ``radius`` or ``desired_speed`` here is positive.

``type`` is one of ``CollisionFreeSpeedModelTordeux2016``,
``CollisionFreeSpeedModel``, ``MotivationCollisionFreeSpeedModel``,
``GeneralizedCentrifugalForceModel``, ``SocialForceModel``,
``AnticipationVelocityModel`` and ``WarpDriverModel``.
``CollisionFreeSpeedModel`` is the JuPedSim 2.0 class of that name; the
original collision-free speed model is
``CollisionFreeSpeedModelTordeux2016``.

Parameter names are those of the model, without a prefix. Parameters
left out take the library's default for the model. The library accepts
these names; any other name is rejected when the scenario runs:

.. list-table::
   :header-rows: 1
   :widths: 30 35 35

   * - Model
     - Per-agent fields
     - Model-level parameters
   * - ``CollisionFreeSpeedModelTordeux2016``
     - ``time_gap``
     - ``strength_neighbor_repulsion``, ``range_neighbor_repulsion``
   * - ``CollisionFreeSpeedModel``
     - ``time_gap``, ``strength_neighbor_repulsion``,
       ``range_neighbor_repulsion``, ``strength_geometry_repulsion``,
       ``range_geometry_repulsion``, ``neighbor_repulsion_anisotropy``
     -
   * - ``MotivationCollisionFreeSpeedModel``
     - ``time_gap``, ``strength_neighbor_repulsion``,
       ``range_neighbor_repulsion``, ``strength_geometry_repulsion``,
       ``range_geometry_repulsion``, ``agent_buffer``, ``range_x_scale``,
       ``range_y_scale``, ``theta_max_upper_bound``
     -
   * - ``GeneralizedCentrifugalForceModel``
     - ``mass``, ``tau``, ``a_v``, ``a_min``, ``b_min``, ``b_max``
     - ``strength_neighbor_repulsion``, ``strength_geometry_repulsion``,
       ``max_neighbor_interaction_distance``,
       ``max_geometry_interaction_distance``,
       ``max_neighbor_repulsion_force``, ``max_geometry_repulsion_force``
   * - ``SocialForceModel``
     - ``mass``, ``reaction_time``, ``agent_scale``, ``obstacle_scale``,
       ``force_distance``
     - ``body_force``, ``friction``
   * - ``AnticipationVelocityModel``
     - ``time_gap``, ``strength_neighbor_repulsion``,
       ``range_neighbor_repulsion``, ``anticipation_time``,
       ``reaction_time``, ``wall_buffer_distance``
     -
   * - ``WarpDriverModel``
     -
     - ``time_horizon``, ``step_size``, ``sigma``, ``time_uncertainty``,
       ``velocity_uncertainty_x``, ``velocity_uncertainty_y``

A per-agent field belongs under ``agent_defaults`` and a model-level
parameter under ``parameters``. A name in the other section is rejected
when the scenario runs, with a message that names the section it
belongs to.

``agent_profiles``
==================

An object of profiles, keyed by profile id. A profile maps an agent
field to a distribution:

.. code-block:: json

   "adult": {
     "radius": {"distribution": "constant", "mean": 0.2},
     "desired_speed": {"distribution": "gaussian", "mean": 1.34, "std": 0.26}
   }

A distribution has ``distribution`` (``"constant"`` or ``"gaussian"``)
and ``mean``, and a Gaussian also has ``std`` (at least 0); all are
required where they apply, and no other key is allowed. The mean of a
``radius`` or ``desired_speed`` is positive. A Gaussian with
``std`` 0 gives every agent the mean. Gaussian draws are clipped to
0.1–1.0 m for the radius and to 0.1–5.0 m/s for the desired speed.

A field a profile leaves out comes from ``model.agent_defaults``. A
profile whose ``radius`` or ``desired_speed`` is neither in the profile
nor in ``agent_defaults`` is rejected when the scenario runs. A profile
may also set any per-agent field of the model, such as ``time_gap`` (see
the table above). Its mean, or its value for a constant, must lie in the
range the model accepts, and for ``GeneralizedCentrifugalForceModel`` the
effective ``b_max`` must not be below ``b_min``. A value that breaks
these rules stops the set-up of the run with a
:py:class:`~jupedsim_scenarios.ScenarioFormatError` whose path names the
field, for example ``agent_profiles.adult.time_gap``. Gaussian draws of
such a field are clipped, each field on its own, to the model's range for
that field. The pair ``b_min`` and ``b_max`` is checked by its means,
for each pair an agent can get: a profile's value over
``model.agent_defaults`` over the library's, and the pair of
``agent_defaults`` alone when a start area has no profiles. Where the
draws give an agent a ``b_max`` below its ``b_min``, the larger of the
two is used for ``b_max``. ``profiles: []`` on a start area is rejected.

The range of ``radius`` and ``desired_speed`` is checked later: a
constant value that JuPedSim does not accept, for example a desired
speed above 10 m/s, stops the run when the first agent is created, with
the path ``start_areas.<id>`` for an initial agent and
``start_areas.<id>.arrivals`` for an arrival.

``exits``
=========

An object of exits, keyed by target id.

.. list-table::
   :header-rows: 1
   :widths: 20 22 12 46

   * - Field
     - Type
     - Required
     - Meaning
   * - ``areas``
     - array of areas, at least one
     - yes
     - Each area is ``{"region": ..., "boundary": outline}``. An area is a
       polygon without holes.
   * - ``max_throughput``
     - number (agents/s), positive
     - no
     - Throughput limit of the whole exit, shared by all its areas.
       Without it the exit has no limit.

An exit may have several areas, also in different regions. JuPedSim
makes them one target, and each agent walks to the area with the lower
travel time from where it is.

JuPedSim counts an agent as arrived when it stands in a 0.2 m floor-field
cell whose centre lies in the area, and agents keep a little away from
walls. Let the threshold depth be the largest agent radius of the
scenario plus 0.35 m (0.55 m for the default radius of 0.2 m). An exit or
waypoint area whose part in its region is thinner than that, and holds
no such cell an agent can stand in, is handed to JuPedSim swept by the
threshold depth both ways across its thin direction, each part of it
only as far as the first wall; plots, checks and the summary use the
area as drawn. Agents therefore reach a thin area up to the threshold
depth before its drawn edge: an agent created within that band of a thin
exit leaves at once (keep start areas that far away, or draw the exit
deeper), the wait at a thin waypoint starts there, and a thin limited
exit removes its agents there. Areas at least the threshold depth deep
are used as drawn.

Two areas of one exit capped at 2 agents/s admit 2 agents/s in total.
Doors that are metered independently are separate exits. An agent that
enters an exit with a limit stops where it entered and joins one queue,
first in, first out. Agents are let through in that order on a schedule
of one every ``1 / max_throughput`` seconds, so a standing queue meets
the limit on average, also when the interval is shorter than a time step
(several agents then pass in one step). An agent that finds the queue
empty and the last release at least one interval ago goes through at
once; a gate that stood idle saves up no releases. At an exit the
agent is removed when it is let through, where it stands. The queue can
push an agent a little out of the exit area, so in a playback it can
disappear just before the area (0.28 m before it in the one case we
measured), and before a thin exit up to the threshold depth before its
drawn edge (see above).

``waypoints``
=============

An object of waypoints, keyed by target id. Exits and waypoints share
one namespace, see :ref:`format-ids`.

.. list-table::
   :header-rows: 1
   :widths: 20 22 12 46

   * - Field
     - Type
     - Required
     - Meaning
   * - ``areas``
     - array of areas, at least one
     - yes
     - As for exits.
   * - ``waiting_time``
     - object
     - no
     - How long an agent waits at the waypoint:
       ``{"distribution": "constant" | "gaussian", "mean": s, "std": s}``.
       ``mean`` is required and at least 0. Without ``std`` the library
       uses 0.
   * - ``max_throughput``
     - number (agents/s), positive
     - no
     - Throughput limit, shared by all areas of the waypoint.

A waypoint has a ``waiting_time`` or a ``max_throughput``, not both. A
waypoint is used only if a route names it.

**Waiting.** An agent that reaches the waypoint walks to a point inside
the area it reached, chosen away from the points of the agents already
waiting there. Its wait starts once its centre lies inside that area as
drawn (or another area of the waypoint in its region), and it stands at
its point until its time is up. In a thin area that JuPedSim gets swept
(see ``exits``), or one too narrow for the agent's body, it stands where
it arrived and its wait starts on arrival. A constant wait is ``mean``
for every agent. A gaussian wait is drawn for each agent and each visit,
so an agent that passes a waypoint twice draws twice, and again waits
from the moment it is inside; draws below 0.1 s are used as 0.1 s.

An agent that does not get inside does not start its wait and does not
go on; there is no time limit for this. A waypoint area too small for
the agents heading to it keeps them until ``max_time``, and the run ends
as ``timeout`` with those agents counted as remaining.

**Throughput limit.** Agents queue as at an exit with a limit (see
``exits``); an agent let through goes on to the next target of its route.

``zones``
=========

An object of zones, keyed by zone id.

.. list-table::
   :header-rows: 1
   :widths: 20 22 12 46

   * - Field
     - Type
     - Required
     - Meaning
   * - ``region``
     - region or connector id
     - yes
     - Where the zone lies.
   * - ``speed_factor``
     - number, positive
     - yes
     - Factor on the desired speed of agents inside the zone. Below 1
       slows agents down, above 1 speeds them up. Values above 3 are used
       as 3.
   * - ``boundary``
     - outline
     - no
     - The zone's area. Without it the zone covers the whole region.

Inside a zone an agent walks at its own desired speed times the zone's
factor. Where zones overlap, the factor furthest from 1 applies, not
their product. A zone on a connector, for example a stair, acts only on
the agents on that connector.

``start_areas``
===============

An object of start areas, keyed by start area id, with at least one
entry. A start area lies in one region; spawning on two levels is two
start areas.

.. list-table::
   :header-rows: 1
   :widths: 18 22 12 48

   * - Field
     - Type
     - Required
     - Meaning
   * - ``region``
     - region or connector id
     - yes
     - Where the start area lies.
   * - ``boundary``
     - outline
     - yes
     - The area in which agents are created.
   * - ``initial``
     - object
     - one of ``initial``, ``arrivals``
     - The population at time zero: ``{"number": n}`` (an integer, at
       least 1) or ``{"density": d}`` (agents/m², positive).
   * - ``arrivals``
     - array of windows
     - one of ``initial``, ``arrivals``
     - Agents created during the run. Each window is
       ``{"start": s, "end": s, "number": n}`` with an optional
       ``"strict": true``. ``start`` is at least 0 and less than
       ``simulation.max_time``, ``end`` greater than ``start``,
       ``number`` an integer of at least 1. Windows must not overlap.
   * - ``profiles``
     - array
     - no
     - The profiles the area mixes: ``{"profile": id, "share": x}`` with
       a positive share; at least one, each profile once.
   * - ``premovement``
     - object
     - no
     - Pre-movement time of the area's agents, see below.
   * - ``routes``
     - array
     - no
     - The routes the area's agents take: ``{"route": id, "weight": x}``
       with a positive weight.

A start area without ``profiles`` takes radius and desired speed from
``model.agent_defaults``; without those, agents have a radius of 0.2 m
and a desired speed of 1.2 m/s.

Shares and weights are relative. When the scenario runs, the shares of
one start area are turned into whole percentages that total 100, by
largest remainder; a share that comes to less than 1 % is rejected. The
initial agents are split by these percentages, again by largest
remainder. Each arrival draws its profile by share on its own, so the
arrivals of a short window need not match the shares exactly.

``premovement`` has these fields:

.. code-block:: json

   "premovement": {"distribution": "gamma", "a": 2.0, "b": 15.0, "seed": null}

``distribution`` is ``gamma``, ``lognormal``, ``weibull`` or ``uniform``.
``a`` and ``b`` are required. They mean: for gamma, shape and scale; for
lognormal, mean and standard deviation of the underlying normal
distribution; for weibull, scale and shape; for uniform, the shortest
and the longest time in seconds. Both are positive for gamma and
weibull; ``b`` is at least 0 for lognormal; for uniform, ``a`` is at
least 0 and at most ``b``. ``seed`` is optional; without it, or
with ``null``, the scenario seed decides. The distributions follow
`doi:10.1016/j.firesaf.2018.12.009 <https://doi.org/10.1016/j.firesaf.2018.12.009>`__.

``routes``
==========

An object of routes, keyed by route id. A route has one field,
``targets``: an ordered array of exit and waypoint ids, at least one.
An exit can only be the last target, since agents leave the simulation
there.

.. code-block:: json

   "routes": {"via_desk": {"targets": ["desk", "street"]}}

The display name and colour of a route are editor state.

``editor``
==========

An object the web editor fills with its own state: display names,
colours, circle definitions, the import source. The library ignores it
when it runs a scenario, keeps it in :py:meth:`~jupedsim_scenarios.Scenario.copy`
and writes it back unchanged in
:py:func:`~jupedsim_scenarios.save_scenario`.

Rules across sections
=====================

.. _format-ids:

Ids
---

Ids share two namespaces:

- **Regions:** region and connector ids together, because both are
  named by ``region``.
- **Targets:** exit and waypoint ids together, because a route names
  both in one list.

An id is unique within its namespace; a clash is rejected. Start areas,
zones, routes and profiles each have their own section, so their ids
only need to be unique there.

Every reference must resolve: each ``region``, ``profile``, ``route``
and route target names an entry that exists.

Regions of areas
----------------

Every area in the file names its region: exit and waypoint areas,
start areas and zones. Coordinates are ``x`` and ``y`` in that region;
the height follows from the region, so ``z`` is never stored. An area
must overlap its region; for a connector, it must overlap the
connector's horizontal projection, the quadrilateral between its two
edges.

Arrival windows
---------------

A window is half-open, ``[start, end)``. Its arrivals are evenly spaced
and the first is due at ``start``: arrival ``k`` of a window with
``number`` agents (``k`` = 0, 1, ..., ``number`` − 1) is due at

.. math::

   t_k = \mathit{start} + k \cdot \frac{\mathit{end} - \mathit{start}}{\mathit{number}}

Outside every window there are no arrivals. Two windows of five agents,
``[0, 5)`` and ``[65, 70)``, create agents at 0, 1, 2, 3, 4 s and at 65,
66, 67, 68, 69 s when nothing blocks the start area.

An arrival is created at the first time step at or after its due time
at which the start area has room. At most one agent per start area is
created in a time step. To find room, an arrival that is not strict tries
at most 8 positions in a time step; a strict arrival tries every
position the start area has. In a crowded start area an arrival can
therefore come a few steps later than a free position would allow. A
blocked arrival waits, also after its window
has ended; the arrivals behind it keep their due times. An arrival that
is still waiting when the run reaches ``max_time`` is not created. The
result then counts only the agents that were created, reports the status
``timeout`` and no success, and gives the number of arrivals not created
in :py:attr:`~jupedsim_scenarios.ScenarioResult.arrivals_not_created`.
A window must start before ``max_time``; it may end after it.

With ``"strict": true`` the run stops with an error as soon as an
arrival of that window is not created at the first time step at or
after its due time. A strict window whose arrivals are due more often
than once per time step is rejected when the run is set up.

Initial population and arrivals
-------------------------------

``initial`` and ``arrivals`` add up. A start area with
``{"initial": {"number": 50}}`` and two windows of 15 agents creates 50
agents at time zero and 30 during the run, 80 in total.

Density
-------

A density counts against the part of the start area that lies in the
walkable area of its region, holes excluded. The number of agents is
``round(density × area)``, with ties rounded to the even number. A
density that gives no agents is rejected when the scenario runs. Radius
and wall clearance apply when the agents are placed.

Placing the initial agents
--------------------------

The initial agents of a start area are placed at random, at least one
agent diameter apart and one radius away from walls. If a placement
cannot fit all of them, the library tries again with up to four further
seeds derived from the run's seed; a seed whose first placement works
keeps its positions. If all five fall short, the set-up stops with a
:py:class:`~jupedsim_scenarios.ScenarioFormatError` at
``start_areas.<id>`` that says how many of the agents could be placed.

:py:func:`~jupedsim_scenarios.max_agents_for_start_area` estimates how
many agents a start area holds: the part of the start area inside its
region, divided by the area of one agent's disc, times a packing factor
of 0.5. For each start area with an initial ``number`` and no arrivals,
:py:meth:`~jupedsim_scenarios.Scenario.scale_agents` checks the scaled
count against this estimate and, where the count changes, places the
agents as a run with the scenario's seed would. The estimate is a rule of thumb, not a
promise: in a narrow start area random placement can fit fewer agents
than the estimate says. Only the placement decides, and only for the
seed it used.

Pre-movement
------------

A start area's ``premovement`` applies to its initial agents and to its
arrivals. Until its pre-movement time has passed, an agent's desired
speed is 0. It does not walk, but under a force-based model such as
``SocialForceModel`` its neighbours can still push it. The clock of an
initial agent starts at time zero; the clock of an arrival starts when
the arrival is created.

Routes and exit choice
----------------------

Every exit and every waypoint a route names becomes a JuPedSim target.
An agent draws one of its start area's routes by weight when it is
created, and visits the route's targets in order; JuPedSim guides it to
each target by travel time, across regions and connectors. A route may
name a target more than once.

A start area without ``routes`` sends each agent to the exit with the
lowest travel time from where the agent is created. This is the walking
time along the floor field, not the straight-line distance: an exit
behind a wall, or one floor up, can be a long walk away.

A route may be closed, that is, end in a waypoint rather than an exit.
An agent on a closed route starts again at its first target when it has
visited the last, waiting or queueing at every visit, until the run
reaches ``max_time``. A scenario needs no exit if every start area has
routes.

A waypoint that no route names is not used.

Examples
========

A small scenario: one floor, ten agents, a waypoint with a 5 s wait and
an exit, joined by one route. This is a file from the library's test
suite.

.. literalinclude:: ../../tests/format/valid/waiting_corridor.json
   :language: json

A scenario on several levels: JuPedSim's staircase example, with two
floors, a stairwell hole, a landing and two stair runs. Each connector
edge is an edge of a boundary or a hole. The point ``(8, 9)`` splits
the stairwell side, so each stair run has an edge of its own. The start
area holds 50 agents at time zero and two arrival windows of 15. Every
agent walks from ``upper`` over ``stair_upper``, ``landing`` and
``stair_lower`` to ``ground`` and leaves by ``street``; the how-to
:doc:`notebooks/howtos/13_staircase` runs it.

.. literalinclude:: ../../tests/format/valid/staircase.json
   :language: json

What a run gives
================

Trajectory
----------

:py:meth:`~jupedsim_scenarios.ScenarioResult.trajectory_dataframe` has
the columns ``frame, id, x, y, z, region``, for every scenario, also one
of a single region. ``region`` is the v3 id of the region or connector
the agent is in, and ``z`` its height there. The table covers all
regions.

``z`` is computed from the geometry: the region's ``height`` on a
region, and on a connector linear between the heights of its ``from``
and ``to`` regions, by the point's distance from the line of
``from_edge`` relative to the distance between the two edges. On our
staircase example this is within 3e-7 m of JuPedSim's own value (the
precision of the trajectory file).

Agent ids are 1, 2, 3, ... in the order in which the agents of this run
were created, initial agents first. They count per run, not per
process, so the same scenario with the same seed gives the same table in
a fresh process, in a process that ran other scenarios before, and in
:py:func:`~jupedsim_scenarios.run_sweep` with several workers. A sweep
saved with :py:meth:`~jupedsim_scenarios.SweepResult.save` keeps these
ids and the region heights ``z`` is computed from;
:py:meth:`~jupedsim_scenarios.SweepResult.load` refuses a file saved by
a version without them.

Status
------

``result.metrics["status"]`` is one of:

- ``completed``: every declared agent was created and left, or the run
  reached ``max_time`` with only agents on closed routes left and no
  arrival outstanding. A closed-route run that reaches ``max_time`` is
  therefore ``completed`` and a success, but
  ``metrics["all_evacuated"]`` stays false.
- ``timeout``: the run reached ``max_time`` with an agent left on a
  route that ends in an exit, or with arrivals not created.
- ``incomplete``: :py:meth:`~jupedsim_scenarios.ScenarioRunner.result`
  was called before the run ended.

Results of earlier releases
---------------------------

Earlier releases ran on JuPedSim 1.4 and steered each agent to a point
of its next target. Now every exit and waypoint is a JuPedSim 2.0
target, and the agents follow routes to the targets' areas. The same
scenario and seed therefore give other trajectories and other times than
before. ``docs/dev/2026-11-29-engine-comparison.md`` in the repository
compares the two ways of routing, both on JuPedSim 2.0, on the scenarios
of the repository with four seeds each: every scenario differs by less
than 10 % in mean evacuation time; the largest difference is the
faster-is-slower example, +7.2 % on four seeds and +5.4 % on twenty.
Each of those scenarios has one exit, no throughput limit and no closed
route, so the comparison does not show how exit choice by travel time,
the queue at a throughput limit or closed routes change results.

One difference is larger: a 500-agent room with a 4 m exit area set
directly into its wall evacuates in 65 s, against 92 s before, about
30 % faster (9.3 agents/s, 2.3 per metre of exit width, against 6.2
agents/s). An exit area in the wall of an open
room lets agents leave along its whole exposed edge; we have not
isolated how much of the difference comes from that. When the flow
through an opening matters, model the door as a gap in the wall with the
exit area behind it (the same 4 m opening with a 2 m passage gives 5.5
agents/s and 102 s), or set ``max_throughput``.

.. _format-what-runs:

What does not run, and known limits
-----------------------------------

No valid file is refused as unsupported. The set-up checks described
above can still stop a run: a share below 1 %, a density that gives no
agents, a strict window denser than one arrival per time step, initial
agents that cannot be placed, a radius or desired speed outside
JuPedSim's range, or a geometry with walkable parts no path reaches.
What the library does not do, or does in a way worth knowing:

- For ``GeneralizedCentrifugalForceModel``, gaussian ``b_min`` and
  ``b_max`` are clipped each on its own and checked by their means; an
  agent whose draw gives ``b_max`` below ``b_min`` gets the larger of the
  two as ``b_max``.

- :py:meth:`~jupedsim_scenarios.ScenarioResult.visualise` refuses a
  scenario with several regions; use
  :py:meth:`~jupedsim_scenarios.Scenario.plot` with ``trajectories=``.
- :py:attr:`~jupedsim_scenarios.Scenario.walkable_polygon` is defined
  for a scenario of one region only; for several, use
  :py:attr:`~jupedsim_scenarios.Scenario.regions`.
  ``ScenarioResult.walkable_polygon`` is the union of all regions in the
  plane, which is not a walkable area for PedPy when floors lie on top of
  each other.
- At most one arrival per start area is created in a time step.
- An arrival with a pre-movement time stands in its start area until
  that time has passed. Agents waiting there take room from later
  arrivals, so a strict window can fail for lack of room. A strict
  window that fails stops the run with a ``RuntimeError`` during the
  run, not at set-up.
- A waiting time without ``std`` uses 0.
- An agent that waits at its hold point moves back and forth by a small
  distance in every time step. Evacuation times do not change, but a
  speed computed frame by frame from the trajectory shows these agents
  as walking. We do not know the cause yet.
- With ``CollisionFreeSpeedModel`` and its relatives a narrow door can
  clog for good: agents form an arch in front of it in which every
  agent's admissible speed is 0, and the run goes on to ``max_time``.
  See the faster-is-slower cookbook notebook.

.. _format-old-files:

Files of the old format
=======================

The library does not load scenarios of the earlier, unversioned format
(a JSON file with ``distributions`` and ``journeys_v2`` next to a
``geometry.wkt``). :py:func:`~jupedsim_scenarios.load_scenario` rejects
them with a message that points to the web app. Open such a file in the
`Web-Based JuPedSim <https://github.com/PedestrianDynamics/jupedsim-web-community>`__
editor, which converts it to format 3, and download it again. The
repository also has a development script,
``scripts/convert_legacy_scenario.py``, that applies the same rules.

A converted scenario can run differently from the original:

- **Exit choice.** An old scenario without routes sent each agent
  through every waypoint with a behaviour, in file order, to the exit
  nearest its spawn position. The conversion writes that route
  explicitly. Where the old exit choice depended on each agent's spawn
  position, fixed route weights match the overall split only, so single
  agents may use a different exit.
- **Arrival windows.** The old runner spread the agents of all windows
  over the span from the first start to the last end, also between the
  windows. A converted file creates each window's agents inside that
  window.
- **Percentages.** An old population given as a percentage of the
  estimated capacity is written as an explicit number.
- **Stage lists.** The old ``journeys`` stage lists had no effect at run
  time and are not carried over.
- **Model names.** The old ``CollisionFreeSpeedModel`` becomes
  ``CollisionFreeSpeedModelTordeux2016``, ``CollisionFreeSpeedModelV2``
  becomes ``CollisionFreeSpeedModel`` and ``CollisionFreeSpeedModelV3``
  becomes ``MotivationCollisionFreeSpeedModel``. Prefixed parameters
  (``gcfm_``, ``sfm_``, ``wd_``, ...) lose their prefix.
- **Other changes.** A waypoint that slowed agents becomes a zone and a
  plain waypoint. A circle keeps its polygon; centre and radius move to
  ``editor``. A time step left to the old loader is written as 0.01 s.

The converter lists everything it could not carry over faithfully.

Schema
======

The format has a JSON Schema (draft 2020-12) with the ``$id``
``https://scenarios.jupedsim.org/schemas/scenario/v3.json``, the
address where this documentation publishes it. It ships with the
package as
``jupedsim_scenarios/schema/scenario-v3.json``:

.. code-block:: python

    import json
    from importlib import resources

    schema = json.loads(
        (resources.files("jupedsim_scenarios") / "schema" / "scenario-v3.json").read_text()
    )

:py:func:`~jupedsim_scenarios.validate` checks a document in Python,
without a JSON Schema library. It raises
:py:class:`~jupedsim_scenarios.ScenarioFormatError` at the first rule
the document breaks; the error's ``path`` says where, for example
``start_areas.office.initial.number``.

.. code-block:: python

    import json
    from jupedsim_scenarios import ScenarioFormatError, validate

    with open("scenario.json") as f:
        document = json.load(f)
    try:
        validate(document)
    except ScenarioFormatError as exc:
        print(exc.path, exc)

Any JSON Schema tool can check the structure against the schema, for
example the ``jsonschema`` package:

.. code-block:: python

    import jsonschema

    jsonschema.validate(document, schema)

The schema cannot express the rules across sections and some value
rules: unique ids per namespace, references that resolve, areas that
overlap their region, valid polygons, a window whose ``end`` is greater
than its ``start``, windows that do not overlap, a window that starts
before ``simulation.max_time``, an exit only as the last target of a
route, ``routes`` for every start area of a scenario without exits,
``a`` at most ``b`` for a uniform pre-movement, and finite
numbers (Python's ``json`` module reads ``NaN`` and ``Infinity``).
``validate`` checks these as well,
and :py:func:`~jupedsim_scenarios.load_scenario` and
:py:func:`~jupedsim_scenarios.save_scenario` call it.
