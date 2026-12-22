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

- `services/solver/stopped.py`: `judge` (an LP stop fails), `optimum_only` (any stop fails), `part_condition`, `WindowJudge`; used on every path of the main run and in the reference, binary check and island solves.
- T6: `sweep.refuse_stopped`, used in `_solve_once` (frontier, front, contingency sweep, both loops), dtc (2), levers, redundancy and `eh_study`. dtc's figures are None on a refused solve.
- T7: `eh_study` here; `issues/01` to `03` for baseline, `ic_sensitivity` and `bundle_chain`.
- T8: also read `gridspine/producers/pypsa_nodal.py` (two solves): both ask for "optimal", right already.
- The margin loop's "unreachable": after two stopped solves the search asked for a margin past the 500% maximum, which answers "infeasible" without a solve. `run_coupling_loop` no longer ends "unreachable" on an infeasible value when a looser one did not solve. When no solve gave a plan, the verdict names the first failure instead of advising a larger budget.
- Cost curve panel: "no plan meets this target" only for an infeasible solve.
- Tests: `test_time_limited_solves.py`, `test_lc06_d05_foresight.py`. T5: `test_stopped_solve_not_served.py`, needs #3081.
- Review finding fixed: a successful AC power flow after the solve replaced the condition with `lopf+ac_pf_ok`, so a stopped MIP read as optimal everywhere. It now reads `time_limit; ac_pf_ok`.

## State (2026-12-22, third session). No PR yet

`test_time_limited_solves.py` passed in parts. `priority-tests.txt` lists the suites that passed; `remaining-tests.txt` those with no result. The two last fixes (AC power flow, a miss after an unsolved value) came during that run: run the loop suites and the AC power flow suites again. `test_operational_rolling`, `test_operational_gap`, `test_process_uc_solve_path` passed on 45e5787d.

## Next

1. Read readers of the condition for the new `<limit>; ac_pf_ok` (`run_gates.lp_condition`, `run_grid_pf:302`, `harness/calculations`): all fail closed by reading, not tested.
2. T5: a trial merge with #3081 (4c6381b2) has import conflicts in `operational.py` and `solver_service.py` (keep both imports), and one at the rolling call: `with _operational.keep_initial_state(network), _stopped.WindowJudge(network) as _judged:`. `test_stopped_solve_not_served.py.txt` here is the T5 test; its 4 tests passed on that merge. Copy it to `tests/` once #3081 is on master.
3. Review findings still open:
   - `solver_service` emits `last_lost_load` without a status guard, so a stopped LP with VOLL > 0 publishes its last iterate's shedding. Guard it; the path tests run with VOLL 0 and miss it.
   - T3 tests: `stopped._is_mip` and `judge` for integer, semi-continuous and unreadable models.
   - T1: a failed myopic period is named in the log only, not in the condition (`test_lc06_d05_foresight` pins the bare word).
   - `coupling.py`: a miss, then a failed solve, then infeasible ends `budget_exhausted` with budget left, and the text says the budget was spent.
   - `infeasible_or_unbounded` reads "no plan meets this target"; the solver has not proved it.
   - `optimum_only` lets `suboptimal` through although its callers subtract optima: ask the gatekeeper.
   - An operational run's gap counts a stopped MIP window as solved.
   - UX: raw words such as `time_limit` in the loop verdict and the cost curve row, nested brackets.
4. Mutants (none run), `prepush.sh`, `tsc` (not finished), ruff (no result), PR body: T8 table, T9 changed tests, overlap with #3060, #3073, #3092. Then GK A2 (7), second pass, UX.
