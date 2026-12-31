# E5-21 builder (investment case ageing) - CLOSED, 31 December

Session: session_01G7qCukTqykNPMGyVvCAn7S. Successor for #3560: session_01G7qCuivkC63sLKhvoffYqe.
Lead: session_01G7qCujeeqpxzhbrTjaevGt.

## Task and PR
- E5-21, PR #3560, branch `claude/ageing-both-sides`, head 072d2cdab39b614d93eaee41f6ebcf324ee8edf5.
- New work on `claude/ageing-both-sides-wip` @43e7d285ef73d34c935c17b309fb04a77c904d9c (072d2cda + 2 commits).

## Done
- Method A; GK, FINANCE, second pass, Security, UX OK on 072d2cda (only on that head).
- Batch 86 red on tests/test_ic_sensitivity_e2e.py (ageing solves re-run in every step); taken out.
- wip: aged solves cached on the aged LP's inputs (`_lp_inputs`, `_lp_config` in
  services/results/ageing.py), current fixed costs copied back onto a reused network.

## Unpublished
- Nothing.

## Next step (lead's messages of 10:53Z and 11:21Z)
1. Join by commit, `git merge --no-ff`, no master: #3635 @9011d06ba29af61bd8f8583eb5f6de62b5e34121
   (clash tests/test_eh_staged_hubs.py), #3622 @4851ff3a9cb7b49fdf3dfc58b5126f2a9ee1b3cb
   (tests/test_hourly_assumption_audit.py). #3327: NOT @ac702d04 (battery wear fault); wait for the
   new head (finance_case.py clash; #3327's month rule stays). Then only TRY #3272
   @667624dd45ccc6670f0ae8343e0099b0c14a997f; if it clashes, tell the lead before pushing.
   #3628 joins after #3560.
2. Run tests/test_ic_sensitivity_e2e.py, test_investment_case_tripwires.py, test_battery_fade.py,
   run_qa_drivers.py, test_ageing_reuse_key.py, test_finance_case_ageing.py (`-m 'live_solve or not live_solve'`).
   If a qa_investment_case NPV moves against 072d2cda: don't push; old/new figure and the PR to
   coordinator and FINANCE. Else push the PR branch and give the lead the head.
3. FINANCE asked (10:26Z): a battery example with a demand charge (staged microgrid) showing all
   sensitivity step NPVs equal with and without reuse, as a table with the final head. NOT done.
4. Reviews on that head: GK finance, FINANCE (reuse list), second pass, Security; UX if words move.
5. #3401, #3447, #3547, #3430, #3269 wait for the new head.

## Finance objections and where they stand
- replacement_rule keys the solve: fixed in 43e7d285.
- Wear's rate from solver settings (`rates_on`): solver settings are all in the key (only `finance`
  is popped); no test of its own.
- Order: key is taken before the solve's fills; the settings the fills read are in the key
  (argued, not tested).
- Capital budget / cost limits that could make the aged solve infeasible: a reused solve was
  feasible with the older costs; NOT checked whether a cost column feeds such a limit when sizes
  are fixed. Open.

## Measurements (at d858166f unless said)
- eh_ipp_hybrid 10-step chain: 363 s before, 193 s after; all step NPVs identical. Only capex
  (battery price moves wear) and degradation steps solve again.
- test_ic_sensitivity_e2e.py: 4 passed, ten_chained 196 s, each_bar 162 s (limit 300 s).
- With/without comparison of all 10 IPP steps: passed (561 s), not kept as a test (CI runs
  live_solve tests).
- Nine template NPVs: equal to the PR's table.
- At 43e7d285: ageing, reuse-key, hourly audit, tripwires: 100 passed; ruff clean.
- Not run on wip: run_qa_drivers.py, prepush.sh, full suite, template parity, tsc.

## Known limits (in the PR text too)
- operational_gap.reference side solve not wrapped in stopped_solves.aside(); UX can-wait tooltip notes.

## Files only the successor should change
- services/results/ageing.py, add_ageing in services/results/finance_case.py.
