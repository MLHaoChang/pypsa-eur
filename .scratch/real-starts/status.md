# Where this stands, 29 December

PR #3416 rests until 4 January, 17:00Z: the owner's priorities for this week (USAGE-PRIO-1, told by the coordinator). No reviews before that. Then go on here.

Contains master 21fe9b3ec. The nine examples were measured on both sides (tables in `pr.md`); that master changes none of them with the old method.

**Reviews.** 474cfde3 went to GK A, GK finance, second pass, UX and Security on 29 December. UX: not OK, five small points (comment 8176559001 on the PR). They are built after that head: the MIP gap can be typed digit by digit (tried in Chromium), next steps on the warnings, "Solver settings › Dispatch (Expert)", names in quotes, steps of unknown precision in their own sentence.

GK finance: OK at 6de7a992 (29 December), with UX's points in. It carries only across a clean merge of master, so GK A's asks need a new one. If #3496 (HiGHS 1.16.1) is on master first, solve ammonia and the concentrator again.

GK A: not OK at 6de7a992 (29 December), four asks, details and test sites in comment 8177877686 on the PR. The three old asks are done. All four are faults of this change, not wishes:

1. Lines sized in a ring: a trial that falls back to the relaxed plan looks cheaper and wins, although a plan with real starts exists. Search with real starts only; fall back for the whole search, and only if it finds none. (`solver_service` `_optimize`/`_size`, `sizing_loop_runner.solve_once`)
2. A process unit of several modules: the fallback raises PyPSA's error and the plan that was found is lost. No fallback where the relaxed method can't be built. (`process_uc.may_fall_back`)
3. After a solve in stages (`module_stages`), `solved_gap` reads the bound of the last linear solve, 0: a finished plan shows a gap of 100 %. The stages must leave their proven bound on the model.
4. In a ring the limit of an hour is set once for all trials: 25 hours on a test clock, past the owner's 24. Take it from the time left before each trial, and count one search as one solve of the study.

The nine examples have no line sized in a ring and no process unit of modules bought in stages as far as known: check that before saying their figures stand.

**Next, in this order**

1. Merge master, then GK A's four asks, tests first.
2. Wide backend tests on the new head: before UX's points 7,904 passed (master 8f0f1df47); on 1bb8353d stopped at 26 % of its first part without a failure. All frontend tests again (14,429 passed before UX's points and before master 21fe9b3ec).
3. Mutants. `real_starts.py` was not run again after the merges. The seven that survive in `ic_sensitivity.py` were tried only against `test_starts_flags.py`, which does not cover those lines: run them against `test_not_compared.py`. Nine survive in `process_plan.py` against `test_process_plan_words.py`, before UX's points: read them.
4. `prepush.sh`, push, PR text (`pr.md`), then send the full sha to the five reviewers.
5. The PR carries `lands-in-batch`: its own full test is skipped and the batch runs it. A green list of checks here is only the small guards.
6. All OKs: `ready for batch <full sha>` to the merge lead. On master: tell the planning lead.

Whichever of #3416 and END-VALUE-1 (`claude/wip-end-value-real-rate`) lands second measures ammonia and the concentrator again.

The rest of this file is the history.

## 24 December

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

1. The concentrator stays out of the short browser journey (one plan takes 9 minutes on a quiet machine); proven by a backend run and said in the PR. No reason to change the method (coordinator, 24 December).
2. Built: plans and comparison sites aim for 0.01 % (limit 1 h), ranked options for 0.1 % (limit 30 min, `process_uc.RANKED`); costs closer than the gaps decide nothing. Measured at 0.01 %: ammonia plan 131 s, site 29 s; concentrator site 228 s, plan stopped by the 2 h limit of the background job after about 57 min without reaching it. Still to do: one concentrator plan with the 1 h limit, to see its gap.
3. Done: possible error beside the NPV, "does not decide", idle plants with period and reason (`results/starts_flags.py`).
4. Done: the report line (`adequacy/process_plan.py`), precision beside the cost, the price sentence.
5. Done: the ramp-limit line is out of the tank test (the test still has to run).
6. Done: `run_gates._binary_check` reads the plan's record (`real_starts.is_exact`).
7. The wider tests on a still copy; moved pins.
7b. GK A's five conditions of 24 December on failed comparison solves: built (`tests/test_not_compared.py`). Where the app ranks: redundancy, frontier knee, cheapest lever, supply systems, design map, tornado, front. Left for the PR text: the times.
8. Release note with run times, nine examples before and after, both journeys, prepush, PR after #3213 is on master. Reviews: GK A, second pass, UX, GK finance.

## Measured on 24 December, quiet machine, real starts at 0.1 %

| Study | Solves | Time |
| --- | --- | --- |
| Ammonia, default | 9 (main 75 s, five of 72 to 82 s, then 118, 28 and 466 s) | 18 min |
| Ammonia, 2 steps, relaxed method for comparison | 1 | 39 s against 77 s |
| Concentrator, 2 steps | 2 (536 s and 545 s) | 18 min |

An old, separate finding: the report's frontier table marks the knee by its place among all points, while the index counts the solved points only (`services/reports/evidence.py`, `_t_frontier`). Not changed here.

## 24 December, evening (head after 24a2ce28)
- Wide backend run: every failure fixed and passed since; master (631971ac) merged, not yet rerun as a whole on the merge.
- Baseline check after a relaxed plan: done, flag `site_starts_check:ok|flagged|unverified`, words, tests.
- New: a switch "Plan process units with real starts and stops" in Solver settings (`process_uc` auto/relaxed). The refusal text already pointed there, but the page had no such setting. UX and GK A to see it.
- Browser journeys: ammonia with real starts does not fit 300 s, so both process-unit examples run their journey with `process_uc=relaxed` (`relaxed: true`; "linearised" is far slower on the concentrator, whose old method was "plain"). Ammonia passes, 119 s. Say so in the PR.
- `template_numbers.py against` (before = master 4f40cbb7 + 2c4bef92, after = 6d94af86): seven examples unchanged except a new empty field `report.process_plan`; ammonia moves (plan 124,500,486 -> 126,543,793 EUR, gap 0.0084 %, ammonia 400.3 -> 411.4 EUR/t, IRR before tax 16.5 -> 16.2 %, redundancy choice now undecided).
- Running: NPV, IRR, both solver costs, yearly cash of all nine (8 % WACC); concentrator at full length with the 1 h limit.
- Every stage switched on for ammonia: 24 solves of 70 to 80 s each on a busy machine.

## 24 December, late (after the two internal reviews)
- Wide backend run on the merge f201a263+: 14,076 passed, 2 failed (allowed settings list, updated; `test_a_failing_fork_leaves_the_others_records` once "stopped" instead of "failed", passes twice alone, code not touched here). All frontend tests: 13,992 passed, 1 failed because its file was being edited, passes since.
- Fixed from the reviews: a stopped plan with an unknown gap is compared with the relaxed sizes and decides no ranking (`UNKNOWN_GAP`); the island's own relaxed plan counts as relaxed; one hour limit also beside other committable units; the case says when its precision is not known, names idle units after a relaxed plan, and no longer says "cannot run"; front, design map and supply systems respect the gaps (`undecided_with`, `knee_open`); price sentence covers whole-number units and stands in the hydrogen and ammonia cost notes; settings texts; assumptions of both examples.
- Not done, say so in the PR: the tornado does not mark a swing smaller than the gaps; `flags` codes are retyped in `baseline_text` and `financeModel.ts`.
- Concentrator at 0.01 %: 1 h limit, 0.102 % reached. Next: mutants, prepush, PR text; #3213 is on master (merged into the branch, 81afba35).

## 25 December, 02:15Z: paused by the coordinator (usage limit, go on only when told)

#3416 is at 576df25a. Everything newer is on `claude/wip-real-starts` only, without a pre-push check: the shared deadline, UX asks 1 to 6, a warning for plans over 2 % from the best one, and the two CI failures of 576df25a (a refusal code without words, a template word in an engine). When told to go on, in this order:

1. GK A's three asks (comment on the PR of 01:54Z):
   - `solve_plan`'s `floor`: the relaxed cost is a bound only when the relaxed method is `linearised`. For `plain` (window base) keep the solver's own bound; without one the gap is not known. Test with a ramp limit on the window base (minimum load 50 %, ramp 10 % per hour, cheap power 2 hours of 8: plain 19,320, real 240).
   - The relaxed solve keeps the time limit while its model still has whole-number variables (blocks bought in whole numbers), and its bound is that solve's bound, not its cost.
   - `Gap.relative` with cost 0 and bound 0 is 0, not infinite.
2. GK A on the deadline: one search to 0.01 % is right. Give the main plan its full hour first and share the rest among the others (about 23 min each at 30 solves). This differs from the coordinator's words of 01:10Z (a share, not a fixed hour); a full hour still ends within the one 24 h deadline: tell the coordinator.
3. #3396 has a clock of the same kind (`services/solver/run_deadline.py`). Whoever lands second joins the two. Tell its builder (session_01G7qCujjHeZbTFZ2ns8JWbG); not told yet. Add it to `plan.md`.
4. Pictures still missing: Results after a fallback in the new warning colour, the Prices tab, the study report with an undecided option: `npm run build`, then `shots.mjs` (about 30 min; the study part takes most of it). `card-shots.mjs` makes the supply systems card.
5. Merge master, pre-push check, push to `claude/real-starts`, PATCH the PR body from `pr.md`. Reviews of the new head: GK A, GK finance, second pass, UX, Security.
6. Time a real concentrator study with `study_time.py` (the 4 h in the PR is an estimate).
7. GK finance's three asks (PR comment of 25 December, about 02:20Z):
   - The concentrator's LCOE (73.28) disappears because the one-hour plan buys 28.6 t of stockpile for 715 EUR. Product equipment under 1 % of the purchases must not withhold it. Add an LCOE column to the PR's table.
   - Aim for 0.1 % for plans on the long window, 0.01 % elsewhere and for the comparison site; the one-hour limit stays. Solve the concentrator again (they get 186,045,748 EUR, no stockpile, LCOE 73.25). This probably also settles step 2: the main plan is then done in about 9 minutes.
   - The investment case's sensitivities need the precision sentence too.
