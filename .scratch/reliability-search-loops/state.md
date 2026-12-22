<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Search loops: state after the fourth session (2026-12-22). Read this first

`handoff.md` has the plan and conditions A1 to A13; its "Still to do" items 1 to 3 are done here.

## Verdicts from GK A2 (14), 2026-12-22

- **A13 GO** as in `handoff.md`. The second solve keeps the time limit and counts in the budget; with no budget left the value did not finish. Tests asked for: `infeasible_or_unbounded` followed by "optimal", followed by "infeasible", and with the budget used up in between.
- **A12 GO**, changed: `unreachable` with proof `tightest_missed` stands even if a looser value failed. The tightest ALLOWED value must have ended "optimal" with a clear miss, the whole LOLE range over the target. The text says that value was solved and misses, and names the values that did not finish. A bracket with a failed value inside stays `budget_exhausted`. Keep the E8-10 test, and add one where the tightest value itself did not finish.

My reading, to be confirmed by GK in the review:
1. The clear-miss rule also applies to `bracket_closed`, and in runs without any failure. The end is then `budget_exhausted` with proof `undecided`, chip "Not decided", and a text that asks for more draws.
2. A failed value outside the closed bracket (looser than the miss, or tighter than the infeasible value) does not weaken `bracket_closed`.

## Built

- `coupling.py`: proofs as above; `unfinished` (was `_unfinished`); `solve_at.without_presolve` is the optional second solve, its row carries `presolve_off: True`; `start_row` no longer depends on the first step.
- `services/solver/assumptions.py::without_presolve(config)`.
- `margin_loop_runner.py`: start at the user's own margin or 0.01%, `tightest` = the ceiling, exact margins for both ends, `after_start`, `same_plan_to`, no clamp; "no margin needed" only when the start does not bind. New record fields `start`, `search_version`, `standard_needed`, `proof`, `bracket`.
- Both runners: all texts come from `loop_words.py`.

## Tests

Pass on this head: `test_adequacy_search.py`, `test_adequacy_coupling.py`, `test_adequacy_search_loops.py`, `test_adequacy_margin_loop.py`, `test_adequacy_abort.py`, `test_harness_run_stepwise_intake.py`, and the search, loop and wording tests of `test_time_limited_solves.py`. Not run: that whole file here, and any other suite.

The two suites that failed there are changed and pass now: `test_studies_off_shared_lock.py` (its coupling run uses a network whose target needs a cap; K2 keeps master's figures on the old network and names what changed) and `test_adequacy_coupling_endpoint.py`.

## Words, agreed with UX (68), built in `services/adequacy/loop_words.py`

Start row "Start: your own margin" / "Start: no margin", counted in the number of solves. A value solved again: note "Solved again, because the first answer did not say whether a plan exists", its first row "no result: infeasible or unbounded, solved again below", "presolve" only in the tooltip. "Met" only by the rule every row has. The verdict's sentences are in the module. Pictures with the PR: a loop with a start row and a next looser value, one with "No reserve margin is needed", one with a value solved again; one dark, one in Guided.

## Changed expectations so far, for the PR body (A11), added to the list in `handoff.md`

- `test_adequacy_margin_loop.py`: the ceiling is a solved value, not a refused row (`test_the_search_stops_at_the_schemas_own_margin_bound`, `test_the_cap_is_never_passed_through_to_the_controller`: 2 solves and a start). `..._validation_failed_ends_the_search...` became `test_an_out_of_reach_margin_is_infeasible_not_a_passing_failure` (own margin over the ceiling). The at-ceiling not-confident test became `test_the_ceiling_is_solved_once_and_ends_the_search`. The two clamp tests became `test_the_ceiling_as_the_answer_is_the_margin_that_was_solved`. Six tests whose fake passed at every margin now miss at the start. The live test samples 400 draws instead of 32, so that its miss is clear.
- `test_time_limited_solves.py`: three controller tests give the outcome by the value asked for, assertions kept except solve counts.
- `test_adequacy_search.py`: "never unreachable with a failed solve" became two tests (A12).

- `test_run_profile_microgrid.py::test_the_hand_off_run_on_each_template`: the loop's solves 1 to 2 (the stated cap, then no cap at all), `standard_needed` is False, and the envelope's sum 5 to 6.
- `MarginLoopPanel.test.tsx`: the number of solves counts the start (5, was "4 + 1 probe solve"); the not-run text says up to 9 solves.

## Built since (gate, panels, words)

- `run_gates`: an `unreachable` record without `search_version` is "unproven", not evaluated, run it again; an old `met` keeps its pass with a note; `granted < wanted` still wins (A9). The gate's copies hold no rows, so A3's exception for rows never applies there: tell the gatekeeper.
- A start that only its second solve settled counts as "no margin needed" too (`margin_loop_runner`, `res["final"]["binding"]`).
- Panels: start row, note for a value solved again, one number of solves, the intro and restore texts. Pictures in `shots/`, made from real records (the unclear answer in `cap-again` is set by hand, its second solve is real).

## Fixed after the two-part review (spec, standards)

1. A slack plan's edge comes from its tightest cap row, period or zone (`slack_edge`), not from the totals; a pass or an infeasible value inside the range drops the edge. Before, one cap could be solved seven times.
2. "The cap never bound" only after the strictest cap was solved and every row was slack.
3. A pass at the loosest value is the answer; costs within 1e-6 are one cost.
4. A start at the ceiling is solved once; no next step is announced after an infeasible start.
5. New record field `own_margin` for the start's label; an infeasible 0.01% margin is named as that, not as "without a margin".
6. An own cap below 0.01 permyriad is not loosened.
7. After a value that did not finish and an infeasible one, the loosest value is tried.
8. Verdicts no longer send the user to a log or a setting they cannot reach.

For the gatekeeper: a looser value over the goal whose range still reaches it does not weaken `tightest_missed`.

## Still to do

Mutants, the affected suites, mp-code-review, prepush, PR body; then reviews. PR 1 goes first.
