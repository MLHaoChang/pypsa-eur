<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

## Changes proposed in this Pull Request

A solve that a time or iteration limit stopped was shown as a completed result. linopy files such a stop under status "ok". A linear problem (LP) then holds the solver's last step, not a plan. On master, one test network with a true optimum of 1,107,100 EUR read:

| Solve | Stopped by | Shown on master | Now |
|---|---|---|---|
| LP, run and queue | time limit | completed, 0 EUR | failed, names the limit |
| LP, run and queue | iteration limit (5 steps) | completed, 95,000 EUR | failed, names the limit |
| Unit commitment (optimum 1,146,500 EUR) | first feasible plan | completed, 6,570,000 EUR | still completed, with its condition |

**Rule.** A stopped LP is a failed solve on every path: full, SCLOPF, rolling, operational and myopic. The failed window or period is named. A stopped unit-commitment problem with a feasible plan stays completed and never reads "optimal". The reliability studies refuse it and name the limit and the gap. LP or unit commitment is read from the solved model, not from the settings.

**Also fixed**
- A stopped LP published its unserved energy and its CO₂ price.
- An AC power flow after a stopped unit-commitment solve hid the stop.
- Both reliability loops ended "unreachable" because of solves that had not finished. They now say that no solve finished, or how many did not.
- The sizing loop accepted a stopped relaxed round, because the project's MIP time limit also applies to those LPs.
- The cost curve said "no plan meets this target" for a solve that a limit stopped.
- The operational gap now says how many windows a limit stopped.

- The cost curve said "every step still buys more" while targets had no result. It now says that those targets may hide a knee.

**Pictures** (`.scratch/time-limited-solves/shots/`). What is filled in and not from a run: `frontier-*`, the statuses of the last three rows (a stop with gap 0.31, an unproven and an infeasible one); `windows-gap-*`, the count of stopped windows; `sizing-expert-light`, the row that holds the verdict. `failure-*` and `windows-expert-light` are runs in the app; `loop-*` show the stored answer of a real loop with a 1 microsecond limit.

**Direct solves outside `run_simulation` (T8)**

| Solve | A stop before this PR | Now |
|---|---|---|
| `operational_gap.reference` | gap measured against a stopped solve | fixed: only an optimum counts |
| `process_uc._solve_window` | two costs subtracted, one unfinished | fixed: "unverified" |
| `island._default_solve` | same | fixed: no objective |
| `sizing_loop_runner.solve_once` | a stopped relaxed round passed | fixed; a stopped binary round with a plan still passes and is named (`_classify_mip` unchanged) |
| `island_survival._solve` | needs "optimal" for a verdict | right already |
| `co2_cap.unreachable` | needs "optimal" | right already |
| `gridspine/producers/pypsa_nodal.py` (2) | needs "optimal" | right already |
| `gridspine/static/campus_milp.py` | reads the status only, but sets no limit | right already |

**Not in this PR.** Both reliability loops still read `infeasible_or_unbounded` as infeasible, as on master, so they can end "unreachable" without a proof; that changes with the search loops (E8-06 to E8-09). The baseline, the sensitivity steps and the bundle steps still accept a stopped unit-commitment plan: `.scratch/time-limited-solves/issues/01` to `03`, each with its line and wrong figure.

**Changed tests**
- `test_lc06_d05_foresight::test_a_limit_stop_with_an_incumbent_completes_but_never_reads_as_optimal` now uses a unit-commitment network. Its former LP case is the new test `test_a_limit_stop_of_an_lp_with_a_finite_objective_is_a_failed_run`.
- `test_lc06_d05_foresight::test_a_limit_stop_without_an_incumbent_fails_at_every_call_site`: the myopic case now also expects the period in the condition.

**Overlap.** #3060 (both loop runners, `coupling.py`, `dtc.py`, `eh_study.py`, `levers.py`, `redundancy.py`, cost curve and loop panels), #3073 (`sweep.py`, `operational.py`, `operational_gap.py`, `process_uc.py`), #3092 (`eh_study.py`, `sweep.py`). Merges after #3081.

**Tests.** 158 mutants of the changed lines, every removed check included (`.scratch/time-limited-solves/mutants.txt`): 151 killed, 7 left:
- `myopic.py:979`, status dropped: equivalent, a failed period returns before the list is read.
- `sizing_loop_runner.py:253` (2): equivalent, the last round of a failed run is the round that failed.
- `dtc.py:712` (2), `solver_service.py:1837` and `:1838`: conditions that were there before; this PR only adds the status to them.

SUITES

## Checklist

**Required:**
- [ ] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [x] The description is human-written and any AI-generated content is marked: this description is AI-generated.

Session: session_01G7qCumALoLRn49Kis2Nu95

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumALoLRn49Kis2Nu95
