=======
How-tos
=======

Short, focused notebooks. Each answers one question a newcomer asks
after the :doc:`bottleneck tutorial <notebooks/bottleneck_tutorial>`.

Notebooks are grouped by goal. The filename prefixes (``00_``,
``01_``, …) are historical and do **not** imply a learning order —
read whichever section matches what you need to do.

The notebooks use pandas, matplotlib and plotly, and PedPy where they
analyse a run. None of these is installed with the library; they come
with the ``viz`` extra:

.. code:: bash

    pip install "jupedsim-scenarios[viz]"

Start here
==========

.. toctree::
   :maxdepth: 1

   notebooks/howtos/00_quickstart

Coming from vanilla JuPedSim
============================

.. toctree::
   :maxdepth: 1

   notebooks/howtos/12_from_vanilla_jupedsim

Inspecting a scenario
=====================

.. toctree::
   :maxdepth: 1

   notebooks/howtos/01_inspect_scenario
   notebooks/howtos/02_visualisation

Changing agents
===============

.. toctree::
   :maxdepth: 1

   notebooks/howtos/03_change_agent_count
   notebooks/howtos/04_change_agent_speed

Routing and zones
=================

.. toctree::
   :maxdepth: 1

   notebooks/howtos/06_set_zone_speed_factor
   notebooks/howtos/07_set_checkpoint_waiting_time

Several floors
==============

.. toctree::
   :maxdepth: 1

   notebooks/howtos/13_staircase

Parameter sweeps
================

.. toctree::
   :maxdepth: 1

   notebooks/howtos/05_sweep_basics
   notebooks/howtos/10_sweep_save_load
   notebooks/howtos/11_sweep_via_copy

Authoring without the web editor
================================

.. toctree::
   :maxdepth: 1

   notebooks/howtos/09_build_from_scratch

Interactive use
===============

.. toctree::
   :maxdepth: 1

   notebooks/howtos/08_interactive_runner
