========
Cookbook
========

Worked examples covering realistic research workflows: model
comparisons, fundamental diagrams, waypoint routing, and parameter
sweeps that touch multiple parts of the API at once.

The notebooks use pandas, matplotlib and plotly, and PedPy where they
analyse a run. None of these is installed with the library; they come
with the ``viz`` extra:

.. code:: bash

    pip install "jupedsim-scenarios[viz]"

.. toctree::
   :maxdepth: 1

   notebooks/cookbook/template_script
   notebooks/cookbook/scenario_api_demo
   notebooks/cookbook/run_to_pedpy
   notebooks/cookbook/model_comparison
   notebooks/cookbook/bottleneck_zone_nt_diagram
   notebooks/cookbook/faster_is_slower
   notebooks/cookbook/stage_routing_square_room
