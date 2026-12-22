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

## Done (WIP, not reviewed)

- `services/solver/stopped.py` (new): `judge` (LP stop fails), `optimum_only` (any stop fails), `part_condition`, `WindowJudge` for PyPSA's rolling loop.
- `judge` used in `objective._no_solution_is_a_failure` (full, SCLOPF, myopic expansion, now also myopic without extendables) and `operational.run_windows`; `WindowJudge` around the rolling loop in `solver_service`; kept MIP stops counted in the condition for rolling, operational and myopic.
- `optimum_only` used in `operational_gap.reference`, `process_uc._solve_window`, `island._default_solve`.
- `failure_taxonomy`: entries for iteration_limit and terminated_by_limit.
- T8 by reading: `co2_cap.unreachable` asks for "optimal", `island_survival` reads the condition, the sizing loop uses `_solved`: right already.

Tests last run: `test_time_limited_solves.py` 7 pass, 4 fail; `test_lc06_d05_foresight`, `test_myopic_feasibility`, `test_failure_taxonomy` 43 pass, 1 fails (the T9 test that pins the old rule). `test_operational_rolling`, `test_operational_gap` and `test_process_uc_solve_path` were cut off at 115 s: **no result, run them**.

## Next

1. T6 and T7. Idea: in `sweep.py`, `refuse_stopped(n, status, condition, sink)`: when `status` is ok and `restore_is_clean(condition or status)` is false, return "warning" with the condition and gap, and clear the sink's figures. Call it after `run_simulation` in `_solve_once`, dtc (2), levers, redundancy, eh_study. That should turn three of the four failing tests green; their row status is compared with the bare word, so allow the gap text. The fourth (margin loop, time-limited LP) was not looked into.
2. dtc reads figures off the network whatever the status: `_bus_unserved_mwh` in the stress table (not `per_load`) and `built_p_nom_mw` in the planning table. Both must be None on a refused solve.
3. T5 after #3081 merges (merge master), T9, T10, release note, mutants, mp-code-review, prepush.
