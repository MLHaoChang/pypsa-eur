# The three ways in one place, and a test of every engine with each

Status: ready-for-agent
Blocked by: -
Size: 1 PR, about 500 lines, new files only
Can start before the new pages: yes, now: it touches no file of an open PR

Owner, 31 December 2026: SOLVE-YEARS-1, SOLVE-YEARS-2. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Several years**. Led by: planning lead. Reviewed by: GK A2, SP18.

## What

Today the choice is spread over two settings (`solve_strategy`, `lf_aggregate_future`), and 15 places compare the text "myopic" on their own. One small module becomes the only place that knows the three ways.

- New `pypsa-gui/backend/services/solver/planning_way.py`: the three ways (all years together, stage by stage, stage by stage with a look ahead), read from and written to today's two settings; no new stored field, no changed figure. `way_of(config)`, `settings_for(way)`, `applies(network)` (false with one year). "Hours in windows" (rolling) is not a way and stays its own setting.
- In the same file, one table: engine or rule, way, and one of `works`, `refuses`, `not needed`, each with the sentence the user reads. Filled from `../solve-years.md` as it is on master today. Later tasks change a row and the code in the same PR.
- New `tests/test_planning_way_matrix.py`: a small site in three stages; every row of the table is run with every way through the engine's own entry point, and the test compares what happens with what the table says. A row marked "silent" in `../solve-years.md` is written as an expected failure with its task number, so it turns green when the task lands. The two rows "not verified" (yearly CO2 limit, investment limit per year) get a real comparison: stage by stage against all years together on a case where both must give the same sizes.

## Files

New only: `services/solver/planning_way.py`, `tests/test_planning_way_matrix.py`, a release-note fragment. No edit to `validation_service.py`, the loops or `schemas.py` here.

## Done when

- The test names every row of `../solve-years.md`; a row without a test fails.
- CO2 limit and investment limit: proven or filed as a fault with numbers, to the planning lead.
- Nothing calls the module yet, so no result moves (rule 7 needs no table).

## Tests

The matrix test above. Mutants: swap two ways in `settings_for`; mark a refusing row as working.

## Not in it

Any change of behaviour (tasks 95 to 100). The page (task 103).
