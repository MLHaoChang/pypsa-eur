# Where this stands, 24 December

Contains master 4f40cbb7 (with #3259) and #3213 at 2c4bef9275 (its later head d9fee0ad is not merged here). No PR. The rules are in `plan.md`.

## Done

- `auto` plans process units with real starts (`process_uc.planning_uc_mode`), wherever one solve covers the horizon. Full year, rolling, myopic and line contingencies keep the old method.
- `real_starts.solve_plan`: the on/off solve, the solve for the prices, then the fallback (relaxed sizes with real starts, then the relaxed plan). Used by `run_simulation` and the sizing loop's `solve_once`.
- The record of the solve holds `plan_method`, `plan_why`, `reached_gap` and `prices`.
- Precision 0.1 % unless `mip_gap_chosen` or another stored gap. The settings screen sets it.
- Time limit 1,800 s a solve (`REAL_STARTS_LIMIT_S`): a placeholder.

Tests that pass: real starts, solve path, sizing loop UC, solve validity, price readers, committable ramp, inactive parts, whole numbers. The other test files that name process units were stopped at 16 % with no failure: run them again (`grep -lE "process_uc|eh_ammonia|eh_concentrator|eh_process|mip_gap" tests/*.py`). Expect pins of both examples to move.

## Measured (`plan_time.py`, a busy machine, no presolve because of E1-39)

| Plan | Gap asked | Seconds | Cost, EUR | Gap reached |
| --- | --- | --- | --- | --- |
| Ammonia, comparison site | 0.01 % | 23 | 201,941,846 | 0.007 % |
| Ammonia | 0.1 % | 68 | 126,590,793 | 0.08 % |
| Concentrator | 0.1 % | 1,750 | 186,045,748 | 0.085 % |

Concentrator: first plan (0.63 %) after 207 s, 0.15 % at 1,069 s, first bound after 76 s. One plan is already longer than the 300 s of its browser journey. The 117.87 m of GK A was measured before the real rate; the figure to compare with is 126,622,455.

## Whole studies (`study_time.py`, a quiet machine)

| Study | Method | Solves | Seconds | Plan cost, EUR |
| --- | --- | --- | --- | --- |
| Ammonia, 2 calculation steps (the browser journey) | real starts | 1 | 77 | 126,543,793 |
| The same | relaxed | 1 | 39 | 124,500,486 |
| Ammonia, default size | real starts | 6 or more | about 75 each | 126,543,793 |
| Concentrator, 2 steps | real starts | being measured | | |

## Built on 24 December, afternoon

- `real_starts.with_the_plans_method`: the study's later solves, the comparison site and the sensitivities use the plan's method. `process_uc="relaxed"` for a relaxed plan. `"real_only"` for a plan with real starts: relaxed sizes may still be tried, but without a plan with real starts the solve fails with its reason.
- This differs from the pair rule in `plan.md` (solve the plan again with the relaxed method when one comparison falls back): such a row now fails and says so. Put it to GK A.
- Solve rule `real_starts`. Settings screen: "Use automatic" and the sentence on process units.
- Price readers: all 27 files read; `test_mip_price_readers.py` lists the ten that do not ask the gate, with the reason.
- The outage simulation of issue 16 (session_01G7qCuiZHbmcoUdyc56RkWJ) reads the solved network and needs `committable` and the limits of the process Links unchanged: tested.

## Next

1. The concentrator: a journey that fits 300 s is not possible with one plan of up to 29 minutes. Options to the coordinator before `SHORT_BUDGET_S` is touched.
2. Time limit from the measurements; the plan and the comparison site of an investment case at 0.01 % (GK finance): not built. Measure the ammonia plan at 0.01 % first.
3. Investment case: possible error beside the NPV ("about"), "does not decide" when it reaches past zero, the plant, period and reason when the comparison site can't run a plant, the note on cash lines priced without starting costs.
4. Report line on the check (GK A's 7 conditions), precision and method beside the cost, the price sentence.
5. Ramp-limit line out of `test_the_site_as_it_stands_runs_the_plant_in_2027_only_with_its_tank`.
6. Read `run_gates._binary_check` and other places that treat "auto" as relaxed.
7. The wider tests (`grep -lE "process_uc|eh_ammonia|eh_concentrator|eh_process|mip_gap" tests/*.py`): 16 % ran, none failed. Pins of both examples will move.
8. Release note with run times, nine examples before and after, both journeys, prepush, PR after #3213 is on master. Reviews: GK A, second pass, UX, GK finance.
