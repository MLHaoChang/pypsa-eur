# After a finance-input edit, Guided Results says 'Out of date. Run again' and the only button offered does not clear it

Status: done (#pending PR; the card naming the stale run and its button stay with PG 14)
Severity: major
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

IPP, solved and with its investment case. Expert > Economics: change the PPA target and 'Save the finance inputs'. Guided step 10 now shows 'Out of date: The inputs changed after the last run. Run again to see the figures.' on Net revenue per year, Project NPV and Project IRR. The only button is 'Run the investment case'; pressing it (POST /api/results/investment_case 200, twice) leaves all three tiles out of date. Only the optimisation (step 9, 15 s) clears them, after which the NPV and IRR read 'Not run yet' and the investment case must be run again: three runs for one edit, and the card names none of them.
Net revenue 'From the optimisation' is also flagged although the finance inputs cannot change a dispatch (I did not confirm whether the WACC feeds the LP discount rate here).

## Why it matters

A dead end: the button the card offers does not do what the card says. A user who only changed a PPA target loses the dispatch figure too.

## Suggested fix

Say which run is stale ('Run the optimisation again') and put that button on the card; flag only the tiles that depend on the changed input. Belongs to the provenance work (PG 14, #2409): `ResultsOutOfDate.tsx` / `ResultsHeadline.tsx`, not touched here.

Shots: shots/09-ipp-out-of-date-after-finance-edit.small.png

## Comments

**Diagnosis (2026-12-09, fingerprint-family session).** The solve's input fingerprint hashes the finance inputs. `_network_input_fingerprint` (`services/workflow_tools.py`) hashes `goal_free_config(solver_config)`. `reliability_goal.NOT_LP_FIELDS` drops `finance_assumed` and `business_case` but not `finance`. So `PUT /simulation/finance` changes the fingerprint, and every optimisation result (net revenue included) reads out of date. `SolverConfig.finance`'s own comment and the PUT's docstring both say it is "in no solve fingerprint". No solve reads it: the LP and the solve path never read `cfg.finance`, so the WACC does not feed the LP. The finance readers are the investment case, the results' currency and the studies. That is why "Run the investment case" can't clear the tiles: the optimisation's verdict is the stale one, and only a re-solve moves its recorded fingerprint. The re-solve then changes the dispatch digest, which stales the investment case: three runs for one edit.
Minimal reproduction: `from_template/eh_ipp_hybrid`, load, then read `_network_input_fingerprint(ctx)`. `PUT /simulation/finance` with `analysis_years` + 1 returns 200 and a different fingerprint. No solve is needed.
The investment case's own key already strips `finance` from its `solver_config` part and keeps it as its own `finance` part (`investment_case_runner.assumptions_digest`), so after the fix a finance edit stales only the investment case. That is correct, and "Run the investment case" then clears it.
Fingerprint-rule question for GK A: dropping `finance` from the hashed config changes the fingerprint of every project whose `finance` is set. Such a project solved before the fix reads out of date once, until it is re-solved. Proposed: keep the key and hash it as `null` (the value a project with no finance inputs has always hashed), so projects without finance inputs keep their fingerprints, and only projects with finance inputs see the one-time "out of date".

**Fix (2026-12-10, session_01G7qCujUDXJZ6k5Zk7gCTwh).** Recipe v2 (`workflow_tools._solve_read_config`) hashes only the finance fields `commercial.field_tags.FINANCE_TAGS` tags as LP inputs (today the currency), in front of v1 and narrowing it (FP-OLD-1), so a finance edit leaves the solve current and stales only the investment case; projects stamped under v1 still read current until their first finance edit. `tests/test_finance_not_in_solve_fingerprint.py`. GK B F4: `adequacy/report.py:_config_hash` already pops `finance` (IC P4 WP4.6b), so no follow-up is filed.
