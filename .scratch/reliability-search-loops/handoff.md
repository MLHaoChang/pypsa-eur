<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Reliability search loops (E8-06 to E8-10): plan, conditions, state

**Newest state: `state.md` beside this file.**

Findings, numbers and harness: branch `claude/engine-check-e8-loops`, `.scratch/engine-check-2026-12-22/`. All five reproduce on master `05ac647b`.

## Third session (2026-12-22): stacked on E8-10

- `claude/time-limited-solves` @c12a7db6 is merged in. In `run_coupling_loop` this branch's search won both conflicts: it claims no proof once any solve failed, which replaces the `unsolved` flag. Merge that branch again: it has since gained `unsolved_end` and the record field `unsolved`.
- `test_adequacy_coupling.py` and `test_adequacy_search.py` pass (55). Three tests of `test_time_limited_solves.py` FAIL here: `..._after_an_unsolved_one_proves_nothing`, `test_a_miss_after_an_unsolved_value_restores_the_proof`, `test_a_search_that_stops_early_...`. Their scripted list of outcomes runs out because the new search asks for other values. Make the outcome depend on the value asked for, and keep what each asserts. The second one expects "unreachable" after an early failure, which this search never says (A12): decide it with the gatekeeper and name the change in the PR body.
- A13, reading sent to GK A2 (14) session_01G7qCukHXsgV2UEkGxhWdJd, no answer yet, not built: on `infeasible_or_unbounded` the loop solves the same value once more with presolve off, as its own row and counted in the solves. A clear "infeasible" is a wall. Anything else is a solve that did not finish, so the run ends as `budget_exhausted` with the E8-10 verdict that names the condition. No new status word. `_is_infeasible` must stop counting `infeasible_or_unbounded`.

## State of this branch (2026-12-22, second session)

Done: the controller, its tests (`tests/test_adequacy_search.py`, new; the seven old tests rewritten in `tests/test_adequacy_coupling.py`) and the coupling runner with its route tests (`tests/test_adequacy_search_loops.py`, new). The new tests fail on master's code. Items 1 and 3 below are done for the coupling loop; its words are a draft for UX.

Open: the margin runner (item 2, E8-08 and E8-09), `run_gates` and the other readers (5, A3, A8, A9), the panels (6), the module docstring of `coupling.py`, release note, mutants, review. **Do not merge.**

Changed old expectations so far, for the PR body (A11):
- `test_adequacy_coupling.py`: first infeasible solve now bounds the search; a miss under 1 MWh is tightened; refinement goes on after a repeated plan; the three clamp tests are replaced by `tightest` tests in `test_adequacy_search.py`; the result has three more keys (`start`, `proof`, `bracket`).
- `test_adequacy_coupling_endpoint.py`: six tests whose fake passed at every cap now miss at a looser one (`max_solves` 2), assertions unchanged except solve and MC counts; the three-mechanisms test uses plans that miss, not an infeasible network; the end-to-end test allows no cap when none is needed.

New record fields: `search_version`, `standard_needed` (False when no cap is needed), `proof`, `bracket`.

## The draft

`run_coupling_loop` got `tightest`, `loosest`, `tolerance`, `start`, `on_start`, `after_start`, and returns also `start`, `proof` (tightest_missed / bracket_closed / none_feasible) and `bracket` (tight, loose, each with its outcome).
- `_bracket` and `_next` work out the next value from the lists of hits, misses, walls and failures.
- A slack plan counts as a miss down to its own edge (`_same_plan_edge`; only when `binding == "voll"`, since a zone cap also scales).
- A run with any failed solve never ends `unreachable` (A12).
- Left in the draft: the module docstring still describes the old rule; the ones on `solved_value`, the hash stop and the energy floor must go.

## Still to do

1. Coupling runner: `loosest` = the project's own `ens_cap_permyriad` when set, else 10000 / min(1, `ens_zone_cap_multiple`), which equals a solve without the cap. A typed `eps0` looser than the own cap is clamped to it.
2. Margin runner: `tightest = to_x(m_ceiling)`; `start = loosest = to_x(max(own margin, PROBE_MARGIN))`; `after_start` returns today's informed step (`m_tight * 1.05`) and records `margin0` / `margin_tight`; `solve_at` returns `same_plan_to` from the tight margin when slack. Then `_solved_margin`, `_ceiling_missed`, `_last_at_ceiling`, `solved_value` and the over-ceiling branches go. Keep exact margins for the start and the ceiling: `to_margin(to_x(m))` has float noise. With no own margin and a probe that does not bind, the start's margin reads 0.
3. When no standard is needed (own one unset and the loosest passes): proposal is `eps_star` / `lever_star` None, nothing written to the settings, and `restore: final` re-solves with the user's own config. `harness/run_loops.engine_applied` compares the edit counter with `start + held`, so `dirty_state.hold` must run only when a value is really held.
4. Words (UX): met with the next looser value tried and its outcome; "already met"; not found within N solves, with the best tried and the untried range; unreachable by `proof`.
5. Records carry `search_version: 2`; add it to `run_gates.LOOP_FIELDS`; old copies as in A3. The gate's copies hold no rows, so the exception in A3 can never apply there: tell the gatekeeper.
6. `simulation.ts`, `LoopPanel.tsx`, `MarginLoopPanel.tsx`: the start row; release note; mutants; mp-code-review; prepush.

## Plan verdict: GK A2 (5), GO with conditions (2026-12-22)

- Point 7 of the plan (no stop on a repeated plan hash): yes. Keep the plateau flag and the reuse of the sampled result.
- **A1** If the project sets the standard itself and the start passes, stop: "already met at your own setting; a looser one was not tried". Never recommend or restore looser than a standard the user set. Try the loosest only from the loop's own default or a value typed for this run. Say "least strict" only when the looser side was tried.
- **A2** Among rows with the same plan hash, `final` is the loosest, whatever the cost's rounding.
- **A3** Stored copies: `met` stays met, with words that a cheaper setting may exist. Only `unreachable` becomes "not evaluated, run it again", unless its rows show the tightest value solved and missed. The other statuses keep today's reading.
- **A4** The start is a candidate only as the same kind of solve (settings, seed, draws). A not-confident start can be `nearest`. Total solves = `solves_used` + `probe_solves` + closing re-solve on every path, abort during the start included.
- **A5** `unreachable` states what was solved (the tightest value and its result, or both ends of the closed bracket): LOLE can rise while the cap tightens. An infeasible loosest value has its own sentence: no feasible plan even without this standard.
- **A6** Say what the loosest value is for each lever and that it equals no standard. If it passes, the advice is that none is needed, never "set the cap to 10,000".
- **A7** When the start is the answer, `restore: final` leaves network and settings as a solve at the user's own setting would; only the user's own choice is written.
- **A8** List every reader of the status in the PR body (`run_gates`, `run_evidence`, `assistant_activity`, `study_chain/feedback.py`, `harness/activity_history.py`, both runners' advice, `eh_study`, the panels). "Start from a tighter eps0" is wrong advice when the untried range is looser than the last infeasible value.
- **A9** `_loop_converged`: the `granted < wanted` branch still wins for a `budget_exhausted` copy, new or old.
- **A10** Scale test (100 kW, 100 MW, 10 GW): the same rows too, not only the same end.
- **A11** Name each old and new test expectation in the PR body. Keep a test for each reason the clamp existed: nothing above the ceiling solved, the ceiling at most once, reported equals solved.
- **A12** A failed first solve with no answer yet, and both halves failed: neither may end `unreachable`.
- **A13** (GK A2 (11), 2026-12-22) `infeasible_or_unbounded` in either loop does not prove that no plan exists. Solve once more with HiGHS presolve off, counted in the solves. "Unreachable" only on a clear "infeasible"; otherwise the loop ends as "could not be judged" and names the condition. One test per loop with such an ending, plus one for the clear infeasible case.
- With #3060 (same files, `cost_reason` on the rows): whoever merges second runs both PRs' loop tests at the trial merge.
- Reviews: GK, a second pass, UX for the texts and the start row.

## E8-10, time-limited solves: planned as a separate, first PR; NO verdict yet

Branch name proposed: `claude/time-limited-solves` (not created). Send the plan again to GK A2 (6).

An LP stopped by a limit has a finite objective, so `solver/objective._no_solution_is_a_failure` (tests for a non-finite one) lets it through. `stopped_lp.py` here, HiGHS, 1,500 hours: stopped at 0.1 s and 0.5 s gives ("ok", "time_limit") and 0; at 1.5 s 30,472,832; finished 30,952,651. The third is below the true minimum, so it is no plan's cost. The main solve and the queue use the same function; not run through the app.

1. In that function: a solve that is not a MILP and stops on time_limit, iteration_limit or terminated_by_limit returns "warning" with its condition. Covers every caller of `run_simulation`.
2. For a stopped MIP that has a plan: one function next to `sweep.restore_is_clean`, with the sizing loop's rule (`sizing_loop._solved`: status AND condition) and `restore_is_clean`'s conditions, used in `_solve_once` and at the direct `run_simulation` calls in `dtc.py` (2), `levers.py`, `redundancy.py`. `_classify_mip` (GK A U5) stays.
3. As issues, for a stopped MIP with a plan: `eh_study._stage_ens_solve`, `results/baseline.py`, `ic_sensitivity.py`, `study_chain/bundle_chain.py`, the main solve and the queue.

Questions for the gatekeeper: is a stopped LP in the main solve a failure that names the limit; and are stopped MIPs refused in the studies, or shown with the gap named. #3060 also edits dtc, levers, redundancy, frontier and front; #3073 and #3092 edit sweep.py.
