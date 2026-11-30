========
Concepts
========

Three objects carry state through ``jupedsim-scenarios``. Knowing
which one you are holding — and what mutating it does — prevents
most surprises.

Lifecycle
=========

.. code-block:: text

   zip / json / directory
            │
            ▼  load_scenario(...)
   ┌──────────────────┐
   │     Scenario     │  mutable; .copy() to branch
   └──────────────────┘
            │
            ▼  run_scenario(scenario, seed=...)
   ┌──────────────────┐
   │  ScenarioResult  │  owns a temp HDF5 file; call .cleanup()
   └──────────────────┘
            │
            ▼  .trajectory_dataframe()  /  .trajectory_file
        pandas / pedpy analysis

   For parameter studies:

       base : Scenario  ──►  run_sweep(base, axes=..., apply=..., seeds=...)
                                       │
                                       ▼
                                 ┌──────────────┐
                                 │ SweepResult  │  .save(...) / load(...)
                                 └──────────────┘

Scenario — the mutable plan
===========================

A :py:class:`~jupedsim_scenarios.Scenario` is the in-memory
representation of one simulation setup: geometry, agents, routes,
solver settings, seed, and time limits. It holds one scenario document
in format version 3 as ``scenario.raw``; :doc:`format` describes its
keys.

It is **mutable**. Every ``add_*`` / ``remove_*`` / ``set_*`` call,
and every direct attribute assignment, changes the instance in place:

.. code-block:: python

    base = load_scenario("bottleneck.zip")
    base.seed = 99             # base is now permanently at seed=99

If you want to keep the original intact — and you almost always do
once you start sweeping or comparing variants — call ``.copy()``
first and edit the clone:

.. code-block:: python

    trial = base.copy()
    trial.seed = 99
    trial.max_simulation_time = 60
    # base is untouched

:py:func:`~jupedsim_scenarios.run_sweep` does this for you per
trial. The copy-first discipline only matters when you assemble
variants by hand. See
:doc:`notebooks/howtos/11_sweep_via_copy` for the worked pattern.

Inspecting the plan
===================

``scenario.plot()`` draws the walkable area with labelled
start areas, exits, zones, and waypoints. It needs matplotlib,
which comes with the ``viz`` extra. Two arguments turn it
into a before/after view of a run:

- ``show_routes=True`` (the default) overlays each route as curved
  arrows in the order of its targets, as listed in the file's
  ``routes`` section.
- ``trajectories=`` takes a ``ScenarioResult`` (or a PedPy
  ``TrajectoryData``) and draws the agent paths from a completed run
  on top of the plan. Use ``show_trajectories=False`` to force it off.

A scenario of several regions is drawn as one panel per region that is
not a connector (so a landing gets its own panel), each connector on the
panel of the region it starts from, and ``plot()`` then
returns a list of Axes instead of one. ``region=`` draws a single region
or connector on one Axes. Trajectories are split by region, so for
several floors pass the ``ScenarioResult`` of the run.

.. code-block:: python

    result = run_scenario(scenario, seed=42)
    scenario.plot(show_routes=True, trajectories=result)

See :doc:`notebooks/howtos/02_visualisation` for the full tour.

ScenarioResult — the run output
================================

:py:func:`~jupedsim_scenarios.run_scenario` returns a
:py:class:`~jupedsim_scenarios.ScenarioResult`. It carries
summary metrics (``evacuation_time``, ``agents_evacuated``,
``frame_rate``, …) and owns a **temporary HDF5 trajectory file**
written by the simulator.

Three things to remember:

- ``trajectory_dataframe()`` materializes the trajectory as a
  pandas DataFrame compatible with :doc:`pedpy <pedpy:index>`, with
  the columns ``frame, id, x, y, z, region`` for all regions. Agent ids
  are 1..N in the order the agents of this run were created, so the
  same scenario and seed give the same table in any process. It
  needs pandas, which comes with the ``viz`` extra.
- ``visualise()`` returns an interactive plotly animation of the run
  — agents coloured by speed, with a play button and time slider.
  Pass ``save_path="run.html"`` to write a self-contained file. It
  needs the ``viz`` extra.
- ``cleanup()`` deletes the temp file. Call it when you are done,
  or wrap your run in a ``try / finally`` block. The file does not
  vanish on garbage collection.

.. code-block:: python

    result = run_scenario(scenario, seed=42)
    try:
        df = result.trajectory_dataframe()
        # ...analysis...
    finally:
        result.cleanup()

Analysis itself is done with PedPy, which takes the trajectory as a
DataFrame. For a scenario of one region:

.. code-block:: python

    import pedpy

    traj = pedpy.TrajectoryData(
        data=result.trajectory_dataframe(), frame_rate=result.frame_rate
    )
    area = pedpy.WalkableArea(result.walkable_polygon)

PedPy works in the plane. For a scenario of several floors, select the
rows of one region first and take that region's polygon;
``result.walkable_polygon`` is then the union of all floors, which
overlap.

SweepResult — the persisted study
=================================

:py:func:`~jupedsim_scenarios.run_sweep` and
:py:func:`~jupedsim_scenarios.run_sweep_from_factory` return a
:py:class:`~jupedsim_scenarios.SweepResult`. It is the artifact
you save, re-load, and analyze across sessions.

- ``to_dataframe()`` returns one row per trial: parameter values,
  metrics, trajectory path.
- ``save(path)`` / ``SweepResult.load(path)`` round-trip a sweep,
  including the per-trial trajectory databases. Useful for long
  studies that you want to analyze separately.
- ``cleanup()`` removes all per-trial temp files.

See :doc:`notebooks/howtos/10_sweep_save_load` for the
save/reload pattern.

Per-area agent parameters
=========================

A start area takes the radius and desired speed of its agents from
the agent profiles it lists (see :doc:`format`).
:py:meth:`~jupedsim_scenarios.Scenario.set_agent_params` writes them to
the start area's own profile; a profile shared with other start areas
is copied first. It writes only the fields it is given, so the others
keep following ``model.agent_defaults``. If the area had no profile
and ``model.agent_defaults`` lacks radius or desired speed, the value
the area used so far (0.2 m, 1.2 m/s) is added there.

.. code-block:: python

    scenario.set_agent_params(0, radius=0.18, desired_speed=1.4)

Other per-agent model fields (for example ``time_gap``) apply to all
agents through ``model.agent_defaults``; set them with
:py:meth:`~jupedsim_scenarios.Scenario.set_model_params`. A profile may
set such a field for the agents it describes. Initial placement and
arrivals resolve the same values. A per-agent model field outside its
range raises :py:class:`~jupedsim_scenarios.ScenarioFormatError` with
its path before any agent is placed;
:py:func:`~jupedsim_scenarios.validate_agent_parameters` takes the
scenario document and makes the same check without running. Gaussian
draws of such a field are clipped to the range. Radius and desired speed
must be above 0, which validation checks; their upper limits are checked
by the setters and, in a document edited by hand, only when the agents
are created (see :doc:`format`).

Where each object lives
=======================

+--------------------+----------------------+----------------------------+
| Object             | Lives in             | Disk footprint             |
+====================+======================+============================+
| ``Scenario``       | Python memory only   | None until you ``save``    |
+--------------------+----------------------+----------------------------+
| ``ScenarioResult`` | Python + temp file   | One HDF5 trajectory        |
+--------------------+----------------------+----------------------------+
| ``SweepResult``    | Python + temp dir    | One HDF5 file per trial    |
+--------------------+----------------------+----------------------------+

Next
====

- :doc:`choosing_an_entrypoint` — pick the right function for the job.
- :doc:`troubleshooting` — common pitfalls and their fixes.
