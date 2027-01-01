# Issue 43 (STAGED-AC-1): state on 2026-12-31

Spec: `git show 876962521f:.scratch/integrated-design/issues/43-ac-power-flow-for-each-stage.md` (branch claude/reliability-network-spec).
Task 26 of `.scratch/integrated-tool-2026-12-31/plan.md` (branch claude/merge-batches-list). A new builder took the
branch over on 31 December; the former builder pushes nothing more here.

## PR 1 (this branch): built
- Done: the flow per period, slack per period with its MW and Mvar, refusals per period, tests, release note,
  `mp-code-review`, mutants of `pf_stages.py` (named GK mutants all killed).
- 31 December: master cf449f89f merged in (one conflict, `tests/test_ac_pf_no_stages.py`: both sides kept).
  `scripts/coord/prepush.sh` on the merged head, cap 1500 s: every step passed; the random-order step was cut
  off at the cap with no failure.
- Mutant survivors for the PR body: `periods` guard reduced to `has_stages(n)` (equivalent: false on a flat
  project); boundary `>` against `>=` at NEED_TOL and at the over-size check; the `Bus`/`SubNetwork` skip in
  `_idle_buses`. `mutants.py` itself stopped on its time budget, so later lines were not all mutated.

## PR body must say
- Lands in the same batch as PR 2 (point 8); hold "ready for batch" for PR 1 until PR 2 is ready.
- Point 5 (E1-42 "not judged") is dropped: built impedance since E1-64; GK GridSpine agreed.
- Templates: only eh_ammonia_staged was run (LOPF + AC PF, 504/504 converged; flow alone fails `pf_no_slack`,
  as before). The other staged templates were not checked.
- Per period, an empty generator `p_set` is read as 0 during the flow, so the balancing unit has MW. A flow
  without stages still leaves it empty (PyPSA; also on master): file it.

## PR 2, slice a (branch claude/ac-pf-per-stage-readers, on top of PR 1 = #3601): backend readers built
- `services/results/flow_periods.py`: the one place that says which part stands in which snapshot (`standing`,
  `buses_standing`, `out_of_service`), which periods have no result (`missing`, `without`, `not_calculated`).
- `stored_flow.notes()` keeps `periods` and `without_generator[].period`.
- `loadflow_summary`: no loading where a branch does not stand (not in the mean, skipped as `not_in_service` when it
  stands nowhere in the window); rows carry `peak_period` and `not_in_service`; `ac_pf.periods` = worst, not
  calculated, "without 2030".
- `results/losses.py` (`periods`), `run_grid_pf.voltage` (an idle bus is not judged, not `voltage_not_finite`),
  `asset_results/compute.py` (loading, mean loading, utilisation), `reports/network_chapters.py` (period per row,
  "without 2030" as a disclosure), `/results/ac_pf/status` (`not_in_service` per period, for the pages).
- Not changed, with the reason: `run_grid_pf.loading` (a refused period's snapshots are not converged, so the
  convergence rule already fails; 0 MW never raises a peak); the harness calculations (`ac_branch_calculations`,
  `losses_calculations`, `branch_calculations`) refuse a project with investment periods; the result workbook's
  Load Flow sheet reads the optimisation only; `retained_results` stores the summary as it is.
- To file: the optimisation's own loading (source `lopf`) has the same 0 % for a link or line that is not built
  yet; masking it would move the mean loading of the staged templates' links. The report chapter reads the key
  `max_loading_pct`, which the summary's rows do not have (`util_pct`).
- Tests: `tests/test_flow_periods.py`, `tests/test_flow_periods_readers.py`.
- Open: plan GO of GK GridSpine (asked 31 December); then mutants, `mp-code-review`, the PR.

## PR 2, slice b (N-1 screen and the three exports name their period or refuse): not started
## PR 2, slice c (the page): waits for the coordinator's answer on how much of the old page changes (plan rule 4)
Frontend files: pages/results/LoadFlow.tsx (notes, KPIs, losses, tables), BranchLoading.tsx, canvas and site3d
loading show 0 % for not in service; api/simulation.ts `AcPfNotes` lacks `periods` and part `period`. The status
route now gives `not_in_service` per period.

## UX verdict on placement (UX reviewer, 2026-12-30): build with these
1. The page's own Horizon filter, no second control. All periods: the worst with its period. One period chosen:
   its figures, period not repeated on every tile.
2. "(2030)" after a value or name, "period 2030" in a sentence, "2030 · <time>" in lists. Never "stage".
3. A missing period: one line at the top, "Period 2030 was not calculated: <reason>. <next step>" or
   "Period 2030 did not converge in 12 of 168 snapshots". Beside a total only "without 2030".
4. "Total energy lost, without 2030"; compare with the optimisation's losses over the same periods, or leave it
   out with its reason.
5. "Highest loading 87 % (2040), without 2030"; no green or "pass" for the whole plan while a period is missing;
   a limit broken in a calculated period stays a failure.
6. "not in service" in the period's cell, no bar or colour. All periods: worst over the periods in service; never
   counted as lightly loaded.
7. Slack: one bus for all periods, only its name; else "a (2030), b (2040)", at most five, then "and N more".
8. The same note in several periods is one line: "In 2030 and 2040: …".
9. Progress "Period 2030, 1 of 3"; a refusal known beforehand is said at the button.
10. Report, assistant and Compare carry the same period and "without 2030".
Projects without investment periods keep today's page.
Pictures for PR 2, light and one also dark: all periods calculated; one refused; one period chosen with a line not
in service; different slack buses; a project without periods.

## Reviews when awake
GK GridSpine, GK app, second pass, UX (PR 2), Security only if `gates.py` or steward says so. Session ids are in
the commissioning brief.
