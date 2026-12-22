<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issues 23, 26 and 25 (first part): state on 22 December 2026

No PR is open. `scripts/coord/prepush.sh`, `mp-code-review` and the mutants have not been run to the end on either branch.

| Issue | Branch | State |
|---|---|---|
| 23 | `claude/control-strategy-reason` | built and tested; the answers of GK and UX below came after the build and are not in it |
| 26 | `claude/generating-plant-reactive` | built and tested as planned; GK's changes below are not in it |
| 25, first part | none | waits for issue 24's PR, session_01G7qCujfujxKpm3zCBww1Jf, asked for its number and sha |

## Before and after

`base.md`: all nine templates on master 05ac647b. `after-23.md`: the templates that had finished with issue 23. Still to run with it: both microgrids, the staged hydrogen hub, the concentrator. Columns: template, state of the control strategy and missing buses, reason, strength per bus, `pcc_reactive`, failing cases of the outage check, its error.

- Solve: `solve9.py <worktree> <template> <out>`; eight take about 2 minutes together. The concentrator needs `'mip_rel_gap': 0.002` added to the solver options, then about 4 minutes; say so in the PR.
- Study: copy `nine_sites.py` to `pypsa-gui/backend/tests/test_zz_nine.py`, set `NINE_IN`, `NINE_OUT` and `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, run `pytest -k "<template>]"`, one process per template, two or three at a time. Remove the copy.
- With `-q` pytest prints no "passed" line here, because the config already has one `-q`.

## Issue 23, left to do

Tests that passed on 312923a7: `test_control_strategy_service.py`, `test_control_strategy_rerun.py`, `test_aa06_displayed_s6c.py`, three frontend files (70 tests), type check.

GK GridSpine (9), plan is right, with these points:

1. Move `grid_readiness._islanding` to a shared place and use it from there (now imported from grid_readiness). The CSV round trip with "[]" is tested.
2. Add the bad case: one stage finite, another empty with no outage named, gives `incomplete`. The code decides per row already.
3. Done: an empty, zero, negative or infinite intact value is never used.
4. The ledger line also says: with that outage the bus is cut off from the grid, so the settings are not checked for island operation.
5. An unreadable record is its own reason ("cannot be read"), never `not_run`. Today it is a 422 with that message (`control_strategy_input_unreadable`), tested.
6. List every reader of `state` in the PR (controlStrategyWords.ts, views_grid.py, `_plan`, `card_rows`, chat, Guided, reports; also stageChain.tsx and ControlsBlock.tsx) and test that an unknown state never shows as a pass or as "run the campus study first".
7. Issue 24's second PR makes strength "not judged" while two opposite links are not stated as one. `_no_strength` should take that case later without a second path.

UX (66), GO on place and order, YES to Guided's Control chapter for the microgrid without an island study:

1. "Does not apply: the connection to the grid is normally open, so there is no grid strength to base this control on." Muted. (The branch says "to set this control by".)
2. "Not available: the grid-strength study failed in the last campus run. Reason: ..." in the warning colour. The reason only in plain words, never raw exception text; without one, leave out "Reason:". No double full stop.
3. "Not yet available: the last campus run has no grid-strength results. Run the campus study again." In Guided the action is named as its button: "Run the grid checks again."
4. Which sentence shows comes from a data field, never from searching the text. The payload has none yet: add for example `cause`: `open_connection`, `failed`, `no_results`.
5. Shots: sentence 1 in Guided (light and dark) and Expert, 2 and 3 in one mode each, the Expert list with the new line.

Open: `strength_error.json` does not say whether its text is a worded refusal or an unexpected exception (`_gc03_screen`). An additional key in the unexpected case would, but `test_campus_planning_strength_stage.py:186` compares the whole record. The hybrid plant's reason today is "loads table has no rows for hour 0; it covers []", a worded refusal that is not plain; issue 24 removes its cause. Ask UX.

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
