<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-10: a solve stopped by a limit counts as a result

Status: in progress, branch `claude/time-limited-solves`, no PR yet

## Reproduced through the app (master 05ac647b, network of `tests/test_time_limited_solves.py`)

| Solve | Stop | App showed | True optimum |
|---|---|---|---|
| LP, main run and queue | time_limit | completed, 0 EUR | 1,107,100 EUR |
| LP, main run and queue | iteration_limit (5 steps) | completed, 95,000 EUR | 1,107,100 EUR |
| MIP, main run | first feasible plan, terminated_by_limit | completed, 6,570,000 EUR | 1,146,500 EUR |

The frontier drew all three stops as points. With the time-limited LP and with the stopped MIP, both loops ended "unreachable". All 11 new tests failed on master.

## Conditions: GK A2 (6), GO, 2026-12-22

(a) A stopped LP is a failed solve for every caller. (b) The studies refuse a stopped MIP, also with a plan; the main solve and the queue keep it completed with its condition; `_classify_mip` stays.

- **T1** Same rule in the operational windows, PyPSA's rolling loop and the myopic step without extendables; the failed window or period is named.
- **T2** A stopped MIP is never "optimal": the run's condition carries the limit, the text says how many windows or periods stopped.
- **T3** LP or MIP from the built model (integer, binary, semi-continuous); unreadable model = failed.
- **T4** time_limit, iteration_limit, terminated_by_limit fail an LP. `suboptimal` and `imprecise` unchanged in the main solve, refused by studies. `classify_failure` names each limit.
- **T5** After a failed stopped LP no result route, save or study serves the dispatch. Mechanism: `partial_dispatch.Watch` in #3081, so **merge after #3081**. Test on the main solve over an earlier good run: results routes, save and reopen, one study that must refuse. Queue: saved network.nc byte-equal. `last_solve_settings`, adequacy report and objective absent.
- **T6** One check next to `restore_is_clean`, status AND condition, keeping `optimal; ac_pf_failed: …`, `lopf+ac_pf_ok` and `ok`, each tested. Used in `_solve_once`, frontier, both runners, dtc (2), levers, redundancy; baseline solve and every point.
- **T7** `eh_study._stage_ens_solve` in this PR. baseline, ic_sensitivity, bundle_chain may be issues with file, line and wrong figure.
- **T8** Table in the PR body of direct solves outside `run_simulation`: `operational_gap.reference` (fix), `process_uc._solve_window`, `island.py` `_default_solve`, `island_survival._solve`, `co2_cap.unreachable`, the sizing loop's LP. Fix or file each.
- **T9** Tests: a real HiGHS stop on an LP with a finite objective, no dependence on machine speed; the stubbed stop at each call site (full, SCLOPF, myopic expansion, myopic without extendables, rolling, operational); a stopped MIP completes in the main solve and is refused in a study; `test_lc06_d05_foresight::test_a_limit_stop_with_an_incumbent_completes_but_never_reads_as_optimal` moves to a unit-commitment network, plus an LP twin that fails, both named in the body. Mutants: each call site, the LP/MIP test, each condition.
- **T10** A finished solve is unchanged: status, condition, objective, dispatch, on one LP and one MIP template with a generous limit.
- Refused rows name the limit and, where the solver gives it, the gap (`sizing_loop_runner._achieved_gap` reads it).
- Reviews: GK, second pass, UX for the failure and row texts. Name the overlap with #3060, #3073, #3092 in the body.

## Done

- `services/solver/stopped.py`: `judge` (an LP stop fails), `optimum_only` (any stop fails), `part_condition`, `judged_windows`; used on every path of the main run and in the reference, binary check and island solves.
- T6: `sweep.refuse_stopped`, used in `_solve_once` (frontier, front, contingency sweep, both loops), dtc (2), levers, redundancy and `eh_study`. dtc's figures are None on a refused solve.
- T7: `eh_study` here; `issues/01` to `03` for baseline, `ic_sensitivity` and `bundle_chain`.
- T8: also read `gridspine/producers/pypsa_nodal.py` (two solves): both ask for "optimal", right already.
- The margin loop's "unreachable": after two stopped solves the search asked for a margin past the 500% maximum, which answers "infeasible" without a solve. `run_coupling_loop` no longer ends "unreachable" on an infeasible value when a looser one did not solve. When no solve gave a plan, the verdict names the first failure instead of advising a larger budget.
- Cost curve panel: "no plan meets this target" only for an infeasible solve.
- Tests: `test_time_limited_solves.py`, `test_lc06_d05_foresight.py`. T5: `test_stopped_solve_not_served.py`, needs #3081.
- Review finding fixed: a successful AC power flow after the solve replaced the condition with `lopf+ac_pf_ok`, so a stopped MIP read as optimal everywhere. It now reads `time_limit; ac_pf_ok`.

## State (2026-12-22, end of the fifth session). No PR yet

- UX (67), session_01G7qCujmycTjSmrzEcewJDk, looked at the shots of c12a7db6 and agreed to the change of text 9 (its second sentence only with a gap). It asked for two fixes, both built and tested here, NOT yet shot again:
  1. The loops' chip: the record's new field `unsolved` (`coupling.unsolved_end`) gives "No result" (no solve gave a plan) or "Not decided" (stopped early on an unfinished solve); "Budget used up" otherwise. The chips have no key but the one of "Not confident", so none was added.
  2. Plan vs operation, first line: "4 of 4 windows have a plan" when a window stopped at a limit.
- Shots to take again, then send to UX: `loop-*` (3) and `windows-*` (3). The others stay. UX had not yet looked at failure-guided, frontier-guided, loop-expert-light, windows-gap-guided.
- Follow-up, not this PR: the cost axis of the cost curve shows "€1.1m" three times and needs one more digit.
- Tests after these changes: the three panel suites (142) and `tsc` pass; of `test_time_limited_solves.py` only the loop and wording tests ran again. NOT run again: the whole file, and the suites that read a loop's record (`test_adequacy_coupling_endpoint.py`, `test_adequacy_margin_loop.py`, `test_adequacy_abort.py`, `test_harness_run_stepwise_intake.py`, `test_studies_off_shared_lock.py`).

### Mutants (`mutants-c12a7db6.txt`; run on 94d1ba12, before the new tests)

150 mutants, the call of each check removed included: 109 killed, 19 survived, 22 not finished (the end of `coupling`, `sweep`, `sizing_loop_runner`, both loop runners, `solver_service`; see the file for what is done). The survivors:

| Survivor | Answer |
|---|---|
| `stopped.py` 65, 74, 97, 98 | new tests: a failed status is never rewritten, the judge can be copied |
| `myopic.py` 771, 1049, 1050 | new tests: an infeasible period is not called stopped; period 2030 is named |
| `operational_gap.py` 216 | new test: a failed window is not counted |
| `objective.py` 756 (2) | new assertions on the log line |
| `coupling.py` 158 (2) | new test without rows (the line moved to `unsolved_end`) |
| `stopped.py` 120 | `test_link_port_frames.py` should kill it: run that mutant against it |
| `coupling.py` 171 | OPEN: a failed row without a condition; add a case to `test_the_words_when_no_solve_gave_a_plan` |
| `myopic.py` 979 `not in` | OPEN, a real gap: no test stops the unit-commitment solve of a period that sizes. Add `("myopic_sized", 1)` to `test_a_run_with_one_stopped_mip_solve_completes_and_never_reads_optimal` |
| `myopic.py` 979, status dropped | equivalent: a failed period returns before `kept` is read |
| `dtc.py` 712 (3) | `is not None` and `empty` dropped: probably equivalent. `is None`: OPEN, check that a dtc suite reads the sizes of a solved plan |

None of the new tests has been run against its mutant yet. Run the survivors and the unfinished ones again on the new head.

`rig/` holds the tools, with this container's paths in them; delete it before the PR.
- `drive.py`: the mutants of `scripts/coord/mutants.py` plus the removed calls, in 4 worktrees at once, relevant tests first, the whole file for a survivor. About 20 minutes. Needs `ids.txt` (`pytest --collect-only`, without a second `-q`) and worktrees `mut/w0` to `w3`. Start: `worker 0 --base`, then `worker 0` to `worker 3`.
- `serve.sh`, `nets.py`, `seed.mjs`, then `shoot*.mjs`. The app holds one project at a time, so activate it first. Wait until Vite is warm. `shoot4` makes the Guided loop and cost curve, `shoot2` and `shoot3` the windows card.

## Next

1. The two open mutants, the reruns above, the unfinished mutants, the 6 shots.
2. T5: once #3081 is on master, merge it. Conflicts: imports in `operational.py` and `solver_service.py` (keep both), and the rolling call: `with _operational.keep_initial_state(network), _stopped.judged_windows(network) as _judged:`. Copy `test_stopped_solve_not_served.py.txt` to `tests/`, delete it here, and run the suites both PRs touch again.
3. `prepush.sh` (not run yet), then the PR with `pr-body.md` (fill in `MUTANTS_AND_SUITES`; its Session line and link still name an earlier session).
4. Reviewers: GK A2 (14) session_01G7qCukHXsgV2UEkGxhWdJd, UX (67); the second pass (16) is archived, look up its successor by title. Tell them your id.
5. All OKs and green CI on the current head: `ready for batch <full sha>` to Merge lead (6) session_01G7qCukWLJoRyh4nHLDzqTs, which also says when #3081 is on master.
6. E8-06 to E8-09 on claude/reliability-search-loops.
