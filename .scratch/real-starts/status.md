# Where this stands, 24 December

Contains #3213 at 2c4bef9275 and batch 67. No PR. The rules are in `plan.md`.

## Done

- `auto` plans process units with real starts (`process_uc.planning_uc_mode`), wherever one solve covers the horizon. Full year, rolling, myopic and line contingencies keep the old method.
- `real_starts.solve_plan`: the on/off solve, the solve for the prices, then the fallback (relaxed sizes with real starts, then the relaxed plan). Used by `run_simulation` and the sizing loop's `solve_once`.
- The record of the solve holds `plan_method`, `plan_why`, `reached_gap` and `prices`.
- Precision 0.1 % unless `mip_gap_chosen` or another stored gap. The settings screen does not set `mip_gap_chosen` yet.
- Time limit 1,800 s a solve (`REAL_STARTS_LIMIT_S`): a placeholder.

Tests that pass: real starts, solve path, sizing loop UC, solve validity, price readers, committable ramp, inactive parts, whole numbers. The other test files that name process units were stopped at 16 % with no failure: run them again (`grep -lE "process_uc|eh_ammonia|eh_concentrator|eh_process|mip_gap" tests/*.py`). Expect pins of both examples to move.

## Measured (`plan_time.py`, a busy machine, no presolve because of E1-39)

| Plan | Gap asked | Seconds | Cost, EUR | Gap reached |
| --- | --- | --- | --- | --- |
| Ammonia, comparison site | 0.01 % | 23 | 201,941,846 | 0.007 % |
| Ammonia | 0.1 % | 68 | 126,590,793 | 0.08 % |
| Concentrator | 0.1 % | 1,750 | 186,045,748 | 0.085 % |

Concentrator: first plan (0.63 %) after 207 s, 0.15 % at 1,069 s, first bound after 76 s. One plan is already longer than the 300 s of its browser journey. The 117.87 m of GK A was measured before the real rate; the figure to compare with is 126,622,455.

## Next

1. Count the solves of the whole study on both examples and their time. Then options to the coordinator, before `SHORT_BUDGET_S` is touched.
2. Set the time limit from that. Plan and comparison site of an investment case at 0.01 % (GK finance).
3. A comparison solve that falls back: the pair rule. The investment case: relaxed plan means comparison site with `process_uc="relaxed"`; case withheld if only the site has no real plan; its possible error; sensitivities use the case's method.
4. Report line on the check, precision beside the cost, the setting's marker, the price note, the eight price readers.
5. Solve rule for projects with process units. Ramp-limit line out of the tank test.
6. `run_gates._binary_check` and the other places that treat "auto" as relaxed: read again.
7. Release note with run times, nine examples before and after, prepush.
