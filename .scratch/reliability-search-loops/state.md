<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Search loops: state after the fourth session (2026-12-22). Read this first

`handoff.md` has the plan and conditions A1 to A13; its "Still to do" items 1 to 3 are done here.

## Verdicts from GK A2 (14), 2026-12-22 (its successor is GK A2 (15))

- **A13 GO** as in `handoff.md`. The second solve keeps the time limit and counts in the budget; with no budget left the value did not finish. Tests asked for: `infeasible_or_unbounded` followed by "optimal", followed by "infeasible", and with the budget used up in between.
- **A12 GO**, changed: `unreachable` with proof `tightest_missed` stands even if a looser value failed. The tightest ALLOWED value must have ended "optimal" with a clear miss, the whole LOLE range over the target. The text says that value was solved and misses, and names the values that did not finish. A bracket with a failed value inside stays `budget_exhausted`. Keep the E8-10 test, and add one where the tightest value itself did not finish.

My reading, to be confirmed by GK in the review:
1. The clear-miss rule also applies to `bracket_closed`, and in runs without any failure. The end is then `budget_exhausted` with proof `undecided`, chip "Not decided", and a text that asks for more draws.
2. A failed value outside the closed bracket (looser than the miss, or tighter than the infeasible value) does not weaken `bracket_closed`.

## Built

- `coupling.py`: proofs as above; `unfinished` (was `_unfinished`); `solve_at.without_presolve` is the optional second solve, its row carries `presolve_off: True`; `start_row` no longer depends on the first step.
- `services/solver/assumptions.py::without_presolve(config)`.
- `margin_loop_runner.py`: start at the user's own margin or 0.01%, `tightest` = the ceiling, exact margins for both ends, `after_start`, `same_plan_to`, no clamp; "no margin needed" only when the start does not bind. New record fields `start`, `search_version`, `standard_needed`, `proof`, `bracket`.
- Both runners: `undecided_copy`, `unfinished_copy`, the untried range, the next looser value.

## Tests

Pass on this head: `test_adequacy_search.py`, `test_adequacy_coupling.py`, `test_adequacy_search_loops.py`, `test_adequacy_margin_loop.py`, `test_adequacy_abort.py`, `test_harness_run_stepwise_intake.py`, and the search, loop and wording tests of `test_time_limited_solves.py`. Not run: that whole file here, and any other suite.

Failing, all because the scenario assumed the old search:
- `test_studies_off_shared_lock.py`: `test_k2_margin_loop_result_is_masters`, `test_k2_coupling_loop_result_is_masters` compare with recorded master results; the coupling run now also tries no cap at all (10,000) and answers "none needed", and the margin run answers with its start, which is not in `iterations`. Six `test_k1_*[coupling]` cases expect a cap to be written, but their fixture needs none: give it an own cap or a target that needs one, keep the assertions.
- `test_adequacy_coupling_endpoint.py::test_the_real_plan_hash_probe_skips_the_mc_on_a_plateau`: probably `undecided` (few draws, target 0.1 h); not checked. More draws should settle it.

## Changed expectations so far, for the PR body (A11), added to the list in `handoff.md`

- `test_adequacy_margin_loop.py`: the ceiling is a solved value, not a refused row (`test_the_search_stops_at_the_schemas_own_margin_bound`, `test_the_cap_is_never_passed_through_to_the_controller`: 2 solves and a start). `..._validation_failed_ends_the_search...` became `test_an_out_of_reach_margin_is_infeasible_not_a_passing_failure` (own margin over the ceiling). The at-ceiling not-confident test became `test_the_ceiling_is_solved_once_and_ends_the_search`. The two clamp tests became `test_the_ceiling_as_the_answer_is_the_margin_that_was_solved`. Six tests whose fake passed at every margin now miss at the start. The live test samples 400 draws instead of 32, so that its miss is clear.
- `test_time_limited_solves.py`: three controller tests give the outcome by the value asked for, assertions kept except solve counts.
- `test_adequacy_search.py`: "never unreachable with a failed solve" became two tests (A12).

## Still to do

1. The failing tests above; a route test per loop for A13 (`unclear` then clear, then still unclear) and one unit test of `without_presolve`; the margin runner's "undecided" text.
2. `run_gates` (`LOOP_FIELDS`: `search_version`, `standard_needed`, `proof`, `start`) and the other readers (A3, A8, A9): `run_evidence`, `assistant_activity`, `study_chain/feedback.py`, `harness/activity_history.py`, `eh_study`, `engine_applied` (nothing is held when no standard is needed).
3. Panels and `simulation.ts`: asked UX (68) session_01G7qCujqkKtcD8jjoJiBoJm for: the start as the first row ("Start: your own margin" / "Start: no margin"), the note "Solved again without presolve", "Met" plus the text "No reserve margin is needed", the next looser value. No answer yet.
4. Module docstring of `coupling.py` (old rule, `solved_value`, hash stop, energy floor), and the comments in `margin_loop_runner.py` that name them.
5. Release note, mutants, mp-code-review, prepush, PR.
