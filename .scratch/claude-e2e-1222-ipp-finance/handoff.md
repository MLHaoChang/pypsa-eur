# Hand-off: land the eight IPP finance fixes

No PR yet, no reviewer OKs, no open NOT OKs. Master is merged (at 9783de26).

Conditions, all built with tests:
- I1: `_bc_staleness_now` and the results workbook read the case through `after_stale_run`. Callers of the case's `staleness(`: `routers/results.py` GET investment_case, `_ics_base` (panel and chat step), GET sensitivities, `_bc_ic_current`, `_bc_ic_check`, `_bc_staleness_now`, `_get_results_workbook`; `results_workbook/scenarios.py`. All pass through it.
- I2 (left out of the first note): `_bc_staleness_now` adds `investment_case` to the block's own `changed`, never through `after_stale_run`; an unreadable key keeps its own reason. Test: `test_an_edit_that_keeps_the_run_adds_the_cases_reason_to_the_blocks_own`.
- I3: `test_ipp_finance_staleness_e2e.py` (edit and undoing, commercial-only edit and undoing, chat step).
- I4: one report read for the check and the owner; second, missing and removed owner tested. `test_the_ic_case_is_the_ic_runs_own_case` changed: the rebuild now gets the resolved owner, not None. Say so in the PR.
- I5: "report currency" when none is recorded. I6: `created_at` on the stored report. I7: `asset_costs` in the asset-write, undo and load lists, `staleTime: 0` for a changed discount rate.
- UX 2's pictures: `.scratch/walkthroughs/e2e-2026-12-22/ipp-finance/shots/*failed-rerun*`, table in that README. The failed status is mocked; the out-of-date case is real.

Left, in order:
1. Done: hub projects open the investment case on section `case` (`chapters.ts` tile, both openers), test first.
2. `scripts/coord/affected-tests.py --jobs 3`: 230 files, over an hour. `affected-tests.txt` here is the partial run on 23c8cc91; files without a line have not run.
3. Full `prepush.sh`, incl. the contract and random-order steps (ruff passed; the mapped frontend tests passed, 689, run separately).
4. Mutants with `--budget` on results.py, investment_case_runner.py, models/finance.py: not started.
5. Open the PR, send the coordinator `review <pr>: GK, second pass`, ask UX 2.

For the PR body, left alone on purpose:
- Expert's `fmtHeadline` still falls back to EUR for a case with no currency.
- `_bc_read_solve` rechecks only the key, so an edit that keeps the run, landing between the check and the read, is not refused; the stored business case then reads out of date (from reading the code, not reproduced).
- After a commercial edit, a value edit that is undone leaves the case out of date until the next solve.
- Reports stored before `created_at` show no time.
- Review suggestion not taken: one helper for `_ic_report_after_stale_run(staleness(...))`.
