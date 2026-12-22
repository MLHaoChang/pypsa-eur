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

## State (2026-12-22, end of the sixth session). No PR yet: waits for #3081

- Mutants: done, `mutants.txt`: 151 killed, 7 left with their reason in `pr-body.md`. The three open gaps have tests.
- The six pictures are retaken and in `shots/`. UX (68) session_01G7qCujqkKtcD8jjoJiBoJm found all eleven right; its one change (the knee sentence of the cost curve) is built and both frontier pictures are retaken. The verdict comes on the PR's sha.
- `test_time_limited_solves.py` (115 tests), both loops' suites, `test_adequacy_abort.py`, `test_harness_run_stepwise_intake.py`, `test_studies_off_shared_lock.py`, `test_adequacy_coupling.py`, `test_lc06_d05_foresight.py` passed before the last two commits. Those added `test_an_infeasible_first_window_is_what_the_run_reports` (passes) and removed one unneeded line in `coupling.py::nothing_solved_copy`: run the loop and wording tests again.
- Follow-up, not this PR: the cost axis of the cost curve shows "€1.1m" three times and needs one more digit.

## Next

1. Once #3081 (claude/gridspine-coherence-01-stale-solves) is on master, merge master. Conflicts: imports in `operational.py` and `solver_service.py` (keep both), and the rolling call: `with _operational.keep_initial_state(network), _stopped.judged_windows(network) as _judged:`. Copy `test_stopped_solve_not_served.py.txt` to `tests/`, delete it here, and run the suites both PRs touch.
2. Delete `rig/` here (the search loops need it for their pictures: that branch has its copy). To use it: replace the scratchpad paths, symlink `frontend/node_modules`, write `vite.shots-8010.config.ts` (port 5180, proxy `/api` to 8010, `fs.allow` the real frontend folder) and set `PYPSA_GUI_API_ORIGIN=http://127.0.0.1:8010`, or every page shows the sign-in.
3. `prepush.sh` (not run yet), then the PR with `pr-body.md` (fill in `SUITES`, and your session id twice).
4. Reviewers: GK A2 (15), the successor of session_01G7qCukHXsgV2UEkGxhWdJd (look it up); UX (68); second pass (18) session_01G7qCuo2Nt1LAKgWndJ6jns. Tell them your id.
5. All OKs and green CI on the current head: `ready for batch <full sha>` to Merge lead (7) session_01G7qCujeeqpxzhbrTjaevGt, which also says when #3081 is on master: tell it your id.
