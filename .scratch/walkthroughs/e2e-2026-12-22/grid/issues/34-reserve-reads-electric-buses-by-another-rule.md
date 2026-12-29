# The operating reserve and the response to a loss read electric buses by another rule

Status: ready-for-agent
Severity: major
Rank: A
Review: GK A
Area: solver (found in the review of #3444; on master too)

## Evidence

A site bus with the carrier "33 kV", a grid bus with "AC", joined by a grid import of 50 MW; gensets on the site, a generator behind the import.

- The gensets hold no response.
- The generator behind the import counts as response to the loss of that same import. The plan imports 50 MW with 30 MW of headroom on the site and reads "optimal".
- The run check says nothing about the carrier in this case.

## What is wrong

`services/solver/operating_reserve.assets` picks its parts with `renewable_fraction._electrical_buses`, a fixed list of names. The losses (`services/solver/scuc.py`) and the rest of the app read `services/carrier_kind.electric_buses`.

## Wanted

- The operating reserve, the fast reserve and the response to a loss pick their parts by `electric_buses`. A bus whose carrier the app doesn't know holds no response that is not certain, and the run check names it.
- A supply behind a grid import is no response to the loss of that import.
- Stored plans that this changes read out of date (`solve_rules`).
- Then `tests/test_scuc.py::test_a_site_with_an_unknown_carrier_gets_no_plan_that_leaves_the_import_uncovered` changes with it.
