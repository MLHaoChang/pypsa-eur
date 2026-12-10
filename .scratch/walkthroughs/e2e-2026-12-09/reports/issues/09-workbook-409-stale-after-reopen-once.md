# Results workbook returned 409 `results_workbook_stale` after solve → investment case → reopen with no edits (once)

Status: done
Severity: major
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

Sequence on a fresh H2 hub project: set site anchor, open, solve, run the investment case, then open the project in a new session and GET /api/results/workbook.xlsx: 409 "The inputs changed since the solve". After one more solve it worked, and the same sequence on the data-centre template and again on the H2 hub (reopen without IC rerun) returned 200. Not reproduced, so the cause is unknown; suspect the input fingerprint differs between a network loaded from disk and the one solved right after creation. The 409 text offers "export the stored run instead" but the picker shows no such control.

Why it matters: a user with a solved, untouched project is refused the export.

Suggested fix: reproduce with fingerprints logged at solve and at export; give the 409 a button for the stored run.

## Resolution

Cause: a template-created project starts with an empty `user_ts`, so its first solve stamps a fingerprint over no stored series. The first save runs `_backup_network_ts_to_user_ts`, which seeds the network's own input series into `user_ts` (H2 hub: the `p_max_pu` of solar_new, solar_park, wind_farm and wind_new, and the `p_set` of process_load). Recipe v2 hashed every `user_ts` entry, so the five exact copies moved the digest: the verdict went from fresh to stale at that save, and the reopen restored the same `user_ts`. The investment case and the reopen were not load-bearing. A re-solve stamped the seeded set, hence "after one more solve it worked".

Fixed by #2524 (dc 17, FP-COPY-1, recipe v3: the fingerprint skips a stored series that is an exact copy of the network's own column; a v2 stamp is vouched for through v3 under FP-OLD-1, so projects already hit recover without a re-solve). `pypsa-gui/backend/tests/test_workbook_reopen_after_ic.py` pins the walk's sequence (anchor, open, solve, investment case, save, reopen, workbook.xlsx): red on 6ef576d5, green after #2524.

The 409's stored-run button (owner: Q2 (a)) is a separate frontend slice after the Reports (3) picker slice.
