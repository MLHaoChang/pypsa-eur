# 3FSH2pXE: build, plan engine and investment case (E1 findings)

Session `session_01G7qCunu65TwcJf3FSH2pXE`. It ends after this note (coordinator, 31 Dec 2026, 10:36Z); whoever takes a task continues from its branch. State: 31 December 2026, 10:50Z. Nothing runs here any more. Files only this session changes: none.

## Open PR: #3231 (E1-14, HUB-FC-1), the case charges only the size a project adds

Branch `claude/case-charges-added-size`, head `2cea86f89587fae8d99fb45b7fa62bf902f6a931`. Its base is still the merged branch `claude/opex-step-and-start-costs`: change the base to `master`.
OK at this head: GK, UX, Security; finance on the logic only. **Open: second pass (18), and FINANCE OK on the final head with figures.**
It was waiting for #3374 #3427 #3433 #3493: all are on master now (20b89ef806). The merge lead has not named the commit yet: ask first.

Next steps:
1. Merge master once. `git merge-tree` shows conflicts in `services/results/finance_case.py`, `test_eh_staged_hubs.py`, `test_lifecycle_cost.py`, `test_template_finance_defaults.py`, `api/types.ts`, and in `pages/results/investment/`: `InvestmentCaseView.tsx`, `businessCaseReport.ts`, `financeModel.ts`, `financeModel.test.ts`.
2. Solve the hubs and both data centres again; state each step in the pinned figures and renew the table in the PR text. Work each figure out independently, don't copy it from the failing test. A figure that moves for another reason: stop, tell finance.
3. #3427 is on master: show "worth €" in the start-size question in the case's money, or name the year.
4. Add to the E1-14 issue: the island study of a campus doesn't know `investment_lifetime` and would spread the purchase over `lifetime` (no shipped example meets it).
5. Take the start-size pictures again (they show an old question text, and an LCOE while the answer is open): `3FSH2pXE/shoot-start-size.mjs`; copy it to `.scratch/engine-check-2026-12-22/shots/` first, its paths are relative.
6. Then GK A2 (head and template figures), second pass (18), finance. UX needn't look again if only figures move.

## Branches without a PR, all pushed

| Branch | Head | State |
|---|---|---|
| `claude/window-state-tests-wip` | `fa1b23aa9bbede8dd0c38bf61bb5aadaa3390fad` | 3 tests (5 cases) for `services/solver/window_state.py`; pass on HiGHS 1.16.1. For a test-only PR |
| `claude/comparison-without-targets` (E1-16, CASE-TARGETS-1) | `492518352f419becb6266630da1a3e407f9aeb4b` | built, on an older head of #3231; full check not run on this head. Merge the new #3231 first, take pictures for UX. Text: `3FSH2pXE/e1-16-pr-text.md` |
| `claude/split-battery-per-period` (E1-21) | `d6fe0c839f14171b86905fd2bbc18d40a7db5a0b` | built with tests, full check not run. Text: `3FSH2pXE/e1-21-pr-text.md` |
| `claude/peak-check-solved-connection` (E8-15) | `20271cbad333d6d939b2dd7cbc19755e687a50fb` | built, full check not run. Text: `3FSH2pXE/e8-15-pr-text.md` |
| `claude/periods-on-their-own-wip` (E1-01, -02, -09, -20) | `37f49d7a1253f89d063bed0639141aa0bec0e2c6` | newest state of the period work, 23 December; three commits past `claude/periods-on-their-own` (`1f224834`). Far behind master |

**The window_state tests** catch 10 small faults that the merged tests let through. Three faults about exact ties still survive (code read, not tested):
- line 89, `p >=` to `p >`: a unit of size 0 without output counts as on; check whether that is right;
- line 216, `ago <= back` to `ago < back`: seems to have no effect;
- line 255, `module > 0` to `module >= 0`: the code looks right; missing test: a unit with a size to choose, a minimum down time and no modules, in a later window.

Lines 122 and 204 were not replayed. Remove `.scratch/engine-check-2026-12-22/e1-36-tests-wip.md` in the PR.

**The period work**, when it joins master, must handle in `services/solver/period_start.py` the row names of E1-32 (`…-com-start-is-on`, `…-com-only-the-off-start[-modules]`, `…-com-modules-start-up`, `-shut-down`, `-down-time-*`, `-stay-up`, `…-com-p-before-committable`, `module_units_{comp}_*`) and of E1-36 (`{comp}-com-up/down-time-in-window-*`, `-stops/-starts-at-the-border`); `steps_above` skips a period's first hour. Name the changed test `test_homer_renewable_fraction.py::test_the_row_uses_the_load_scaled_by_carrier` in the PR, measure the ammonia figures again, correct the text of issue E1-20. Finance needs the template table only.

## The "gaps" test (#3563, merged 30 December, `b33f7796a12596780b7dc005e1678c396c6d570f`)

A project whose stored results cover only some hours can be saved again. All 294 affected test files passed on 1.16.1. Still owed, a small PR on the coordinator's word:
- a test that a run clears the mark: open such a project, `earlier_results.had_gaps` is true, run with no undo before it, mark gone (`partial_dispatch.Watch.complete`; the second reviewer tried it, it works);
- `process_uc.py:891` writes its network copy past the export guard while `_ic_demand_built`, `_ic_tier_built`, `_ic_group_net_built` may be True; netCDF refuses that, and the check may then read "unverified". Only the failing write was reproduced.

## Not started

- **E1-24** (rank B, after E1-21): growth must not be switched off silently; name the limit and the year, apply the asset's own limits.
- **E1-23** (rank C, after E1-21): must cover the solve rules and the fingerprint marks.
- **E1-15**: CO2 in the case, no double booking per emission source, prices per period, money year. Take the ledger flag `co2_price_not_a_cash_flow` and the subtraction in `value_flows._cost_breakdown_total` away together (`co2_override.co2_cost_items`); `co2_removal_items` gives the credit, remove `co2_removal_credit_not_a_cash_flow` with it; when the kept price can't be read, `co2_removal_credit` must be None (#3247, comment 7994185620).
- **E5-25** (GRID-PRICE-1), **E1-65**, **E5-27** (last).
- #3307 was closed unmerged; see whether its successor has its tests (three plants; neighbour without limits).

Small follow-ups, noted up to 30 December; check each against master first:
- `rare_outages._stores_alike`: `shape(s)` must also compare `energy_series`, with a case in `test_stores_built_in_different_years_are_not_alike`.
- #3374's `RESULTS_WRITTEN` put-back (`assumptions.py`, `solver_service`) should join `partial_dispatch.Watch`.
- Tests: `results.py`, `eh_front.py`, `eh_report.py` without their out-of-date fields; from #3099: agreement that is not `firm`, agreement on another link, ramp wrapper in the process-unit check.
- "has no row" of `_check_rows` in windows (`committable_ramp.py`); tonnes counted as MWh in `economics_by_carrier` and `asset_economics`.
- A new solve rule that reaches a flat study year also goes into `services.study.run_hashes.STUDY_RULES`.

## How to test

`PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, `SECRET_KEY` set, one file per process, HiGHS 1.16.1. **Check `highspy` before and after each run:** the session's start hook put 1.14.0 back several times here, and results on 1.14.0 don't count. Before a push also `test_packaging_requirements.py`, `test_hourly_assumption_audit.py`, `tests/run_qa_drivers.py`. `test_campus_electrical_service.py` alone takes 42 minutes.
Template tables: `python -m pytest -q -p tests.conftest --rootdir=. -c pytest.ini <script>` in `pypsa-gui/backend`, with `TID=<template> OUT=<file> LABEL= PATCH=`. Scripts: `3FSH2pXE/lcoe_table3.py` (LCOE; replaces `_makes_electricity` of an old branch, adapt it) and `3FSH2pXE/period_table.py`.

Left unpushed on purpose, already on master in another form: E1-59 (same as E1-36), two early LCOE branches (#3146 and #3248 do it), an early copy of the per-period limits (#3201).
