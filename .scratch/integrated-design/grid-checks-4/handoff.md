<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issues 23, 26 and 25 (first part): state on 22 December 2026

| Issue | Branch | State |
|---|---|---|
| 23 | `claude/control-strategy-reason` | PR #3107, in review |
| 26 | `claude/generating-plant-reactive` | built and tested as planned; GK's changes below are not in it |
| 25, first part | `claude/open-connection-outage-check` | built, stacked on `claude/one-connection-checks`; see `issue-25.md` there |

## Before and after

`base.md`: all nine templates on master 05ac647b. `after-23.md`: all nine with issue 23. Columns: template, state of the control strategy and missing buses, reason, strength per bus, `pcc_reactive`, failing cases of the outage check, its error.

- Solve: `solve9.py <worktree> <template> <out>`; eight take about 2 minutes together. The concentrator needs `'mip_rel_gap': 0.002` added to the solver options, then about 4 minutes; say so in the PR.
- Study: copy `nine_sites.py` to `pypsa-gui/backend/tests/test_zz_nine.py`, set `NINE_IN`, `NINE_OUT` and `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, run `pytest -k "<template>]"`, one process per template, two or three at a time. Remove the copy.
- With `-q` pytest prints no "passed" line here, because the config already has one `-q`.

## Issue 23: done

All of the gatekeeper's points 1 to 6 and the UX reviewer's points 1 to 5 are built; point 7 (issue 24's "not judged") moves into the state `not_evaluated` when issue 24 merges. `after-23.md` has all nine templates.

- `cause` (`open_connection`, `no_converter`, `failed`, `no_results`) selects the sentence; the page and the service hold the same sentences (parity test), Guided names its own button.
- The intact value stands alone only when every single outage was solved (`outage_method` starts with "full N-1"). Every outage that cuts a bus off is named, also beside a finite worst case.
- UX point 2: "Reason: ..." is left out. The run keeps only exception text; the sentence links to the grid readiness list, whose strength rows carry it (UX, 22 December).
- Readers of `state`: `controlStrategyWords.ts` (state line, `rowForUnit`), `CampusControlStrategySection.tsx`, `ControlsBlock.tsx`, `ControlChapter.tsx` and `stageChain.tsx` (shown past `not_run`), `results_displayed.py`, `_plan` (apply and card refuse with 422), the chat tool. The Results workbook reads none of it.

PR #3107. The review of the UX reviewer added the visible line "The outage of ... cuts bus ... off from the grid. These settings are not checked for island operation." in both modes, from the field `cut_off` (`cutOffWords`). All nine templates in `after-23.md` were run on code commit 0571b173; later commits do not change those values.

Found on the way, not part of this issue: the API process died twice while a campus run was working (segmentation fault, then bus error), once when a project was created from a template and once when another project was opened. `create_from_template` writes `network.nc` without the netCDF lock (`routers/projects.py`, `eh_builder().export_to_netcdf`); in the second crash two threads were reading netCDF files, one of them under the lock (`grid_readiness._project_inputs`), so another reader does not take it. The cause is likely, not proven.

## Issue 26, left to do

On the branch: `is_generating_plant` in `gridspine/ingest/campus.py`, `Campus.generating_plant`, `pcc.generating_plant`, the unjudged row in both compliance tables, "peak export", panel line, form label, workbook key, 14 tests in `tests/gridspine/test_generating_plant.py`. The wider tests were running: one failure early in the backend group, not looked into, probably because files were edited while it ran. Repeat `tests/gridspine/test_campus_{study,compliance,reactive,grid_code,taps,invest,milp}.py`, `test_harmonic_filter_campus.py`, `test_voltage_stability.py`, and in the backend `test_results_workbook_views_grid.py`, `test_campus_grid_code_service.py`, `test_eh_ipp.py`, `test_campus_electrical_service.py`, `test_bundle_campus.py`.

GK GridSpine (9): GO with option A (leave the sizing), changed as follows:

- A1. Where compensation above 0 is recommended or bought for a generating plant (sizing table, both investment methods, their cost lines), the row itself says: "sized for the limit of demand sites, which does not apply to this site".
- A2. `pcc_reactive` is unknown with measures too (done).
- A3. Tell the planning lead that issue 09 replaces this sizing.
1. **The draft must not write `generating_plant: true`** (the branch does: remove it from `producers/campus.py` and its test). The class is calculated at each run; the key is only the user's override. The campus form shows the calculated class with its reason ("no electrical load in the campus file") and lets the user change it. All nine campus files keep their bytes.
2. The requirement and the detail say whether the class is calculated or stated. Stated "generating plant" with a load in the file: the detail names both.
3. A power factor stated by the user (`requirement_from(..., pf=...)`) is the site's own agreement: the row stays judged, pass and fail, with the sentence that the reactive range is not checked. Only the profile's `q_range_demand` makes the row unknown.
4. Where the draft left out a load, the detail names it; if the campus file does not keep that list, say so in the PR body.
5. The override accepts only true or false (done).
- More tests: a load added to the campus file later makes it a demand site again and a broken limit fails; a stated power factor on a generating plant, one pass and one fail; compensation above 0 carries the sentence in both investment methods.
- List all readers of `requirement` and of `pcc_reactive` "unknown"; none may count it as a pass. Tell the generic engine, session_01G7qCukZvbi1GEBToTrZwqP, the function's name.

The branch touches the same places as issue 24's conditions 6 and 7: use one form of "not judged"; whoever lands second merges and runs the nine templates again.

## Issue 25, first part: plan

In `planning_campus`, with `campus.tie_normally_open`, every case becomes `not_judged`, fails and unit outages included, imported lists too, with the reason "the outage check does not run on the island load flow yet". Reuse issue 24's `not_judged` list and "incomplete". `_planning_counts` must accept both forms: only the passes not judged (24) and all cases not judged (25). A closed connection stays as today.

Answer of issue 24's builder, session_01G7qCujfujxKpm3zCBww1Jf: stack on its PR 1, `claude/one-connection-checks` (conditions 1 to 6 and 10); 7 to 9 are in PR 2, `claude/one-connection-sizing`. `not_judged` in the summary is now a **count**, not a list. `_planning_counts` calls a record unreadable when that count is above 0 and `unstated_connections.reason` is empty: this case needs a reason of its own there, added in the PR for 25. Ask for the PR number and sha; the answer promised to session (4) will not reach you.
