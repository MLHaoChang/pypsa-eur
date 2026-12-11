# te 58 follow-up: test gaps the results.py mutation run found after #2217 merged

Status: done

`scripts/coord/mutants.py routers/results.py tests/test_results_read_study_solve.py` ran against #2217's head and stopped at its time limit: 85 killed, 26 survived. Each survivor is a line no test fails on:

- The no-solve gate (`if run is None: return _not_solved()`) in `grid_risk_production_of`, `get_lcoh`, `get_losses_summary` and `get_billing`. The no-solve sweep doesn't fail when these gates are removed, probably because a later check answers 204 anyway. Make the sweep tell the gate from a fallback, or name these routes as exempt, with the reason.
- `_side_results` (`run.source == 'study'` dropped), `get_renewable_fraction` (`_solved_settings(...) or {}`), `get_reserve_margin` (`run.solved_settings() is None`), `get_results_workbook_views` (`from_study is not None`), and `_headline_cards` (`run or _results_run()`).
- `_solved_settings` line 253 (`state is None and n is None`). Every caller passes both or neither, so this one is likely equivalent.

The full list is in `mut-results4.txt` from the te 58 session (not kept). Re-run with a longer timeout per file, or split by route.

## Result (te 72)

`scripts/coord/mutants.py` re-run per route (line ranges of each route, serial, 240–400 s per mutant, tests narrowed with `-k`):

| route / function | killed | survived |
|---|---|---|
| lcoh, losses, billing (gate and payload lines) | 7 / 5 / 7 | 0 |
| `_side_results` | 7 | 0 |
| `get_renewable_fraction` | 6 | 0 |
| `get_reserve_margin` | 4 | 0 |
| `_headline_cards` | 9 | 0 |
| `_solved_settings` (lines 238–262, 253) | 17 + 6 | 0 |
| `get_results_workbook_views` (with the pg14 / past-run tests) | 20 | 1 equivalent |

Gates: the no-solve sweep never listed lcoh/losses/billing/grid-risk; a new test per route patches `_results_run` to None and asserts 204 (a removed gate would 500 on `run.network`).
Equivalent: `solved or study_solve.fallback() is None` (line 3507): `fallback()` already returns None when the live solve is ready, so the `solved` operand adds nothing.
Not equivalent: `_solved_settings` line 253 (`state is None and n is None`): a state or a network alone must not resolve a run; tested.
