# Mutants on the lines this branch changed

`scripts/coord/mutants.py` on 0f83b796, each module against one test file. Survivors that showed a gap got a test and are killed since.

| Module | Mutants | Survivors left | Why they stay |
| --- | --- | --- | --- |
| solver/periodized_costs.py | 42 | 7 | 416: without an inflation the pass writes the same rates; 444 (5) and 447: guards for frames PyPSA always fills |
| finance/engine.py | 40 | 2 | 521 and 533: exactly at the tolerance of 1e-9 |
| commercial/lp_bindings.py | 20 | 11 | the inflation is stored only on a network with periods (2379), so the guards at 2063, 2064 and 2104 repeat it |
| excel_workbook.py | 8 | 0 | |
| results/finance_case.py | 35 | 5 | 2341 (2): `_cycling` holds the same rule; 2348 (1 of 2): zero hours cannot be solved; 2363: a battery without a wear life, not tested; 2371: PyPSA always has the column |
| routers/results.py | 10 | 2 | the note's guards: the read returns an empty list either way |
| asset_schema/derive.py, adequacy/redundancy.py, solver_service.py, network_crud.py, validation_service.py | 22 | 0 | |
| routers/projects.py | 21 | 0 | |

Eleven more put in by GK A2 (14) and the second pass (18) by hand, three of them the same: all killed by tests now (`test_real_rate_paths.py`).
Not run: modules that only pass the rate on (templates, assumptions, edit card, compare, reports).
