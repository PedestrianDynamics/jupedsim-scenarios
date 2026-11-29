# Conversion notes for the repository's old scenario files

Each old scenario file in the repository was converted to format v3 with
`scripts/convert_legacy_scenario.py`. Below are the notes the converter
printed for each file. A file with no notes converted without loss.

## `tests/golden/fixtures/anticipationvelocitymodel`

No notes.

## `tests/golden/fixtures/collisionfreespeedmodel`

No notes.

## `tests/golden/fixtures/collisionfreespeedmodelv2`

No notes.

## `tests/golden/fixtures/collisionfreespeedmodelv3`

No notes.

## `tests/golden/fixtures/flow_near_capacity`

No notes.

## `tests/golden/fixtures/generalizedcentrifugalforcemodel`

No notes.

## `tests/golden/fixtures/socialforcemodel`

No notes.

## `tests/golden/fixtures/warpdrivermodel`

No notes.

## `tests/fixtures/four_start_areas`

No notes.

## `examples/assets/bottleneck-zone`

- simulation: dt was left to the loader; written as dt=0.01
- journeys: the old stage lists had no effect at run time and are not carried over

## `examples/assets/waiting-stage-corridor`

- simulation: dt was left to the loader; written as dt=0.01
- journeys: the old stage lists had no effect at run time and are not carried over
- routes: the file has none; the implied route through jps-checkpoints_0 to the nearest exit is written explicitly

## `examples/cookbook/scenario_files/bottleneck-zone`

- simulation: dt was left to the loader; written as dt=0.01
- journeys: the old stage lists had no effect at run time and are not carried over

## `examples/cookbook/scenario_files/faster-is-slower`

- simulation: dt was left to the loader; written as dt=0.01
- journeys: the old stage lists had no effect at run time and are not carried over

## `examples/cookbook/scenario_files/stage-routing-square-room`

- simulation: dt was left to the loader; written as dt=0.01
- journeys: the old stage lists had no effect at run time and are not carried over
- routes: the file has none; the implied route through jps-checkpoints_0 to the nearest exit is written explicitly

## `examples/cookbook/scenario_files/waiting-stage-corridor`

- simulation: dt was left to the loader; written as dt=0.01
- journeys: the old stage lists had no effect at run time and are not carried over
- routes: the file has none; the implied route through jps-checkpoints_0 to the nearest exit is written explicitly

## `tests/fixtures/corridor_simple.json`

- simulation: dt was left to the loader; written as dt=0.01

## `tests/fixtures/issue_15_narrow_exit.json`

- simulation: dt was left to the loader; written as dt=0.01

## `examples/assets/bottleneck.zip`

- simulation: dt was left to the loader; written as dt=0.01
- obstacles: not carried over; their outlines are already holes of the walkable area

## `examples/assets/journeys.zip`

No notes.

## `examples/assets/quickstart.zip`

- simulation: dt was left to the loader; written as dt=0.01
- obstacles: not carried over; their outlines are already holes of the walkable area

## `examples/assets/scenario.zip`

- simulation: dt was left to the loader; written as dt=0.01

## `examples/cookbook/scenario_files/Rimea-10.zip`

- simulation: dt was left to the loader; written as dt=0.01

## `examples/cookbook/scenario_files/template-scenario.zip`

- simulation: dt was left to the loader; written as dt=0.01
