# The dispatch digest of a solve differs from its saved copy's

Status: done
Severity: minor
Area: finance / investment case (found diagnosing finance-2 walkthrough 04, #2493; GK B (86) asked for it as its own issue)

## What

`dispatch_status.dispatch_digest` hashes the result tables' bytes. A save then reload changes those bytes with no change to the solve:
- PyPSA's exporter writes only output columns that differ from the attribute default, so an all-zero column (the data-centre template's idle UPS and BESS `storage_units_t.p`) reloads as no column;
- a −0.0 price is written as +0.0.

Seen on the data-centre template: solve, save, run the investment case, then load the saved copy. The IC assumptions part `dispatch` is `6eb5…` saved vs `57f5…` live.

## Why it may matter

The investment case's key includes `dispatch`, so a reopened project (dispatch read from the file) may read its investment case as changed until it is run again, though nothing changed. Unconfirmed on the reopen path: check `GET /results/investment_case` `report.stale` after save, switch away and reopen.

## Constraint (GK B)

A fix must keep existing records' digest bytes. Stored IC reports and other records carry today's digest, so a new rule must still match them (cf. FP-OLD-1's recipe list for the input fingerprint). It needs its own plan to GK B before building. `ic_sensitivity.same_dispatch` already compares value for value (#2493), so the sensitivities are not affected.

## Triage (2026-12-19)

Confirmed on the reopen path: `eh_datacenter`, solve, run the investment case, save, open another project, reopen: `GET /results/investment_case` reads `stale: true`, `changed: ['dispatch']` (`57f5…` → `6eb5…`). Frames captured where `_hash_frame` reads them show exactly two differences; the objective, snapshot weightings, the optimised capacities, every other table, column order and index are equal:

1. `storage_units_t.p`: `ups_battery`, `bess_new`, `bess_smoothing_new` are all zero, so the exporter leaves them out;
2. `generators_t.p`: 336 cells are −0.0 live and +0.0 reloaded (`hash_pandas_object` tells them apart). This is why removing the idle storage alone did not cure it.

## Comments

2026-12-19, SCU 15d (real app, rig `.scratch/site-commercial-ux/shots/k5-scenarios-rig`): the reopen path is confirmed. Solve, run the investment case, save, reload: `GET /results/investment_case` gives `report.stale=true`, `changed=['dispatch']` (live right after the run: `stale=false`). Removing the template's idle storage units (and their stored owners) did not cure it, so something besides the all-zero columns differs too. The workbook Scenarios sheet and the party view's "Across scenarios" read the same staleness, so a saved scenario shows "Out of date" there instead of a figure.
