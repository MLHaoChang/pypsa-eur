# te 58 follow-up: test gaps the results.py mutation run found after #2217 merged

Status: ready-for-agent

`scripts/coord/mutants.py routers/results.py tests/test_results_read_study_solve.py` ran against #2217's head and stopped at its time limit: 85 killed, 26 survived. Each survivor is a line no test fails on:

- The no-solve gate (`if run is None: return _not_solved()`) in `grid_risk_production_of`, `get_lcoh`, `get_losses_summary` and `get_billing`. The no-solve sweep doesn't fail when these gates are removed, probably because a later check answers 204 anyway. Make the sweep tell the gate from a fallback, or name these routes as exempt, with the reason.
- `_side_results` (`run.source == 'study'` dropped), `get_renewable_fraction` (`_solved_settings(...) or {}`), `get_reserve_margin` (`run.solved_settings() is None`), `get_results_workbook_views` (`from_study is not None`), and `_headline_cards` (`run or _results_run()`).
- `_solved_settings` line 253 (`state is None and n is None`). Every caller passes both or neither, so this one is likely equivalent.

The full list is in `mut-results4.txt` from the te 58 session (not kept). Re-run with a longer timeout per file, or split by route.
