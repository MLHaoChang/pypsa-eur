<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Before and after on the nine templates, and state of issues 24 and 23

Written 22 December 2026 for the next builder. Branch `claude/one-connection-checks`, no PR yet.

## How to run

1. `solve9.py <worktree> <template> <out>` per template, with `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`. The ids: `eh_datacenter`, `eh_h2_hub`, `eh_microgrid`, `eh_ipp_hybrid`, each of the first three also with `_staged`, `eh_ammonia_staged`, `eh_concentrator_staged`. `NINE_GAP=0.005` loosens the gap (0.5 %) for the concentrator: name it in the table. Eight took about 10 minutes together, three at a time. The concentrator was still running after 20 minutes at a gap of 0.11 % (time limit 3,000 s) and was stopped.
2. Copy `nine_sites.py` to `pypsa-gui/backend/tests/test_zz_nine.py` in a "before" worktree and in the branch, set `NINE_IN` and `NINE_OUT`, run `pytest -k "<template>]"` with `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, delete the copy. The hybrid plant's solved file already carries the field; the code before the change ignores it.
3. `table.py <folder> after`, with the results in `<folder>/base` and `<folder>/after`.

"Before" is master 05ac647b with #3074 (a4edf2ae, by way of 3448b283) and #3075 (2bc57b06) merged.

## Results (all nine)

"After" is 66aaa977. The later commits change results only for a project with an unstated pair, and no template has one. Fails of cases:

| Template | Outage check | Control strategy | Reactive power | Transformer loading |
|---|---|---|---|---|
| Data centre | 5 of 16 fail, unchanged | ready, unchanged | pass | pass |
| Data centre, staged | 12 of 48 fail, unchanged | incomplete at IT_BUS, unchanged | pass | pass |
| Hydrogen hub | 2 of 12 fail, unchanged | incomplete at HUB, unchanged (issue 23) | pass | pass |
| Hydrogen hub, staged | 6 of 36 fail, unchanged | incomplete at HUB, unchanged | pass | pass |
| Ammonia, staged | 6 of 24 fail, unchanged | incomplete at HUB, unchanged | pass | pass |
| Microgrid | 4 of 18 fail, unchanged (issue 25) | not_run, unchanged (issue 23) | pass | pass |
| Microgrid, staged | 12 of 84 fail, unchanged | not_run, unchanged | pass | pass |
| Concentrator, staged (solved at a gap of 0.5 %) | 6 of 36 fail, unchanged | incomplete at SITE, unchanged | pass | pass |
| Hybrid plant | **error, now 2 of 8 fail**: the loss of its one cable, at maximum import and at maximum export | **not_run, now incomplete at POI** (single connection, issue 23) | pass (issue 26) | no transformer |

The session on issue 23 got the same "before" on plain master 05ac647b, solved on its own (concentrator at 0.2 %).

## State, 22 December, 13:55 UTC (read this first; it replaces what differs below)

**PR 1** (`claude/one-connection-checks`): code unchanged since 8e569a43. It contains #3074 at 5a23b053 and #3075 at 2bc57b06, both still open. Left: the tests below, `mutants.py`, UX's pictures, the code review skill, `prepush.sh`, the PR.

- One sentence may change: UX (67) was asked whether "The split of the flow over two links may cause this fail" becomes "... may be the only cause" here too (`SPLIT_FAIL_NOTE` in `campus_study.py`; `test_one_connection.py` has the old words once, in `test_no_case_passes_on_a_connection_that_may_be_two_halves`; `CampusElectricalPanel.test.tsx` on PR 2's branch too).
- Tests run on bd9271a5 without a failure: `tests/gridspine`: test_cable_r_lg05, test_campus_freq_tie_open, test_campus_grid_code, test_campus_island_frequency_driver, test_campus_island_ranking, test_campus_planning_strength, test_campus_psse_driver, test_campus_ratings, test_campus_run_pin, test_campus_series_capacitors, test_campus_strength_rerun, test_campus_study, test_campus_torsional_modes, test_campus_voltage_stability, test_converter_controls, test_current_tdd_campus, test_dyr_wecc, test_dyr_writer, test_emt_network, test_emt_pack, test_emt_pack_contract2, test_emt_pack_readback, test_emt_series_caps, test_emt_workbook, test_engine_cage, test_excel_workbook, test_external_slice, test_external_source, test_flicker, test_flicker_campus, test_flicker_mixed_steps, test_frequency, test_frequency_cuts, test_frequency_events, test_freshness_record, test_gfm_settings_driver, test_gfm_tuning, test_grid_code_process, test_grid_code_sagc_schema, test_grid_code_strength_keys, test_grid_code_us_profile. To run: the files that import `campus_study` and those after `test_dyr_repca1_shared.py`, 139 in all, less these. `affected-tests.py --base 3448b283`: 14 of 207 files, all passed (five `test_adequacy_*`, `test_aa06_displayed_s6c`, four `test_asset_schema_*`, `test_assistant_route_parity`, `test_bulk_part_rederive`, `test_bundle_campus`, `test_bus_flag_truthy`). The campus files take about 4 minutes each.

**PR 2** (`claude/one-connection-sizing` @f4e64f941dc4c6e67e6c0a9eb8bf61fd04efc09d): PR 1's branch is merged in. The four studies are built in the backend:

- Voltage control: `SPLIT_CHECKS` has `q_v_droop` and `poc_pq_band`; the points of the P-Q chart too.
- Voltage-stability margin: always unknown where it would pass, because the code cannot tell whether the user stated the power factor. `grid_readiness._links_not_stated` turns the scorecard rows.
- Harmonic scan: `_screen_not_judged`; "clear" becomes "not evaluated". The filter design is one row "not evaluated" (`Site.not_judged`).
- Sub-synchronous screens: the same; no torsional band has a limit (`not_judged` in the band, read by `load_smoothing.band_gate`). `_uif_as_drawn` keeps a flag of one state from being lost behind the other.
- Harmonic distortion, current distortion, flicker, dip and restart give the same result either way (tested).

New tests, all passed: `tests/gridspine/test_one_connection_screens.py` (13), `tests/test_one_connection_screen_rows.py` (10); `test_one_connection_sizing.py` (12) after the merge; `test_ssti_screens_campus.py` and `test_harmonic_scan_campus.py` (18). Not run after the change: the other files that read these studies (`test_voltage_control`, `test_campus_voltage_stability`, `test_campus_series_capacitors`, `test_campus_torsional_modes`, `test_ssti_band_limits`, and in the backend the `test_campus_*_stage`, `test_grid_readiness_*`, `test_torsional_bands`, `*ssti_source*` files, `test_one_connection_readers`).

Left in PR 2, all in the frontend unless named:

1. `CampusHarmonicScanSection.tsx` `ResonanceRow` shows every verdict but "flag" as **pass**: "clear" is pass, anything else must be unknown. Add "not evaluated" to `HarmonicResonance.verdict`.
2. `harmonicFilterWords.ts`: words for a note that says two links may be one connection (now the generic sentence).
3. `equipmentSchedule.tsx`: the chip reads "One connection or two: not stated". `EquipmentScheduleTab.tsx`, the total: "Without N items that have no price", with a singular.
4. `AfterRunChecks.tsx`: a row that is "not checked" because of the pair shows the reason as text.
5. The sizing table's sentence for a group that is too small: "may be the only cause".
6. UX was sent the texts for the scorecard, the scan table and the filter block on 22 December; no answer yet.
7. Pictures, mutants, code review, `prepush.sh`, a PR body.

Told on 22 December: issue 23 that `control_strategy.py` changes in PR 1; GridSpine 02 to send its PR number and the function that matches elements by name.

## Issue 24: state, 22 December, 13:45 UTC

**PR 1, `claude/one-connection-checks`**, conditions 1 to 6, 8 and 10, part B and `transformer_loading`:

- Condition 8 (strength) moved here from PR 2 because GK GridSpine (9) set this limit: a site without a load and with an unstated pair gets no strength verdict in PR 1. With it: the scorecard's three strength rows (also for a run from before the check, `unstated_not_recorded`) and the reason in the control strategy.
- `transformer_loading` is final here: its detail no longer recommends a size for a possible half.
- The outage check, the other compliance rows, the field and UX's texts are as before; see the release note.

Left: the full tests on the final code (below), mutants, screenshots, code review skill, `prepush.sh`, the PR once #3074 and #3075 are on master. The body names what still passes wrongly until PR 2: "adequate" in the sizing table, purchases and the equipment schedule for a half, voltage control, the voltage-stability margin, the harmonic impedance scan, the sub-synchronous screens.

**PR 2, `claude/one-connection-sizing`** @0f67e639, stacked on 3c278771: sizing table, both investment methods (MILP run with it), equipment schedule, app texts, with tests: `tests/gridspine/test_one_connection_sizing.py` and `tests/test_one_connection_readers.py`. First merge PR 1's branch into it: strength, control strategy and `_compliance_not_judged` are now the same in both; take PR 1's side, and delete the strength test from the sizing file (it is in `test_one_connection.py`).

Left in PR 2, GK GridSpine (9)'s answer of 22 December, standing with (10):

1. Voltage control: pass becomes unknown, a fail stays with the note, rows that only read the grid code's settings stay.
2. Voltage-stability margin: the same rule. It stays judged only where the user states the power factor for this study and the grid source holds the voltage at the connection point; if the code cannot tell, unknown.
3. Harmonic impedance scan and sub-synchronous screens: "pass" or "clear" becomes unknown with the reason, a fail or "check" stays with the note. No filter or other measure derived from such a scan is recommended as fitting. Resonance frequencies may be shown, marked as calculated with the pair as drawn. If PR 2 grows above about 1,500 lines without tests, these two scans get their own PR directly after, and PR 2's body names them.
4. All ask `run_unstated`. One test each with GK's case (load 140, wind 60, import link 90, export link 100, import 80 MW): never "pass" without the field.
5. Harmonic distortion, flicker, dip and restart: one test that GK's case gives the same result stated as one and not stated. A study where they differ falls under the rule.

UX (67)'s answer on PR 2's texts, 22 December; nothing of it is built yet:

1. Transformer table: right. For a group that is too small: "The split of the flow over two links may be the only cause: <reason>", in place of "may cause this fail" (`SPLIT_FAIL_NOTE`, which PR 1 uses too: ask UX whether PR 1 changes with it). "—" for the size is fine.
2. Equipment schedule: chip "One connection or two: not stated"; the rating cell stays "Not judged", the full reason stays in the criterion column. If the schedule or its export shows a total cost, it says what is missing: "Without N items that have no price", with a singular form.
3. Control strategy: right; the sentence must name where the user states it, as in PR 1 (`unstated_reason` does).
4. Checks after the run: "not checked" stays, but the row must show the reason as text.

Pictures for PR 2: the transformer table with one "not judged" and one "undersized" row (also in dark), the equipment schedule, the control state; Guided and Expert where the block is in both. UX waits for PR 1's pictures.

## Tests

Final code of PR 1: `test_one_connection.py` 52 passed. `test_grid_readiness_gc03.py` 80 passed, `test_control_strategy_service.py` 97 passed.

On 66aaa977, before the last edits: 79 of the files of `tests/gridspine` passed, no failure: all `test_campus*.py`, `test_carries_hour.py` and, in alphabetical order, up to `test_dyr_repca1_shared.py`. Rerun those that import `campus_study`, run the rest. `affected-tests.py` (206 files with `--base 3448b283`) had 16 passes, no failure, when it was stopped; start it again on the final code.

PR 2 at 0f67e639: its two new files and `test_one_connection.py` passed, frontend type check clean. Not run on the final code: `CampusElectricalPanel.test.tsx` (one expectation corrected after the run; "keeps reading while the backend cannot be reached" timed out on an overloaded machine), `test_equipment_schedule.py`.

Four cores: run at most four processes at once, or timed tests fail.

GridSpine 02 (session_01G7qCumXvaWUjexaQz68Ska) merges campus files by `pypsa_name`; whoever lands second teaches its merge the list `pypsa_names`.

## Conditions of issue 24 compared with the branch

1 same two buses, else refused by name: done. 2 size per direction, then the larger: done. 3 leads back to every link: done; every other reader of `pypsa_name` looks up units, not cables. 4 old projects: widened by condition 6, see above. 5 counted once, and a changed field makes the campus out of date: done, by the results' network fingerprint and by the refusal of a run.

## Issue 23: plan, nothing written (empty branch `claude/control-strategy-reason`, not pushed)

It does not need 24, so it can branch from master.

- `control_strategy.proposal()`: no strength table, no record and no manifest: `not_run`. Then manifest missing: `unknown`; changed: `stale`; only then the recorded reason, new state `not_evaluated`: the note in `STRENGTH_META` (open connection), "The grid-strength study failed: ..." from `STRENGTH_ERROR`, or "no grid-strength results; run again" for a run that has neither.
- `_strength`: smallest value over `sk_intact_mva` and `sk_worst_mva`. The intact value alone counts only where `sk_worst_mva` is empty **and** `islanding_outages` (a text such as `['GRID-HUB-1']`) names an outage; a ledger line names that outage. Older test tables have no `sk_intact_mva` column: as today.
- Data centre: IT_BUS has a finite worst case and one outage that cuts it off, DC_MV-IT_BUS-1. It must stay as it is.
- Words: `controlStrategyWords.ts` (new state, shows the reason), its type in `campusElectrical.ts`, the tool text in `campus_control_strategy.py`. `ControlChapter.tsx` and `results_displayed.py` line 856 hide the chapter only for `not_run`, so it would appear for the microgrid with the reason: ask UX.
- `views_grid.py:397`, named in the issue, is the grid-forming settings view, which has its own `not_run`; I found no control-strategy view there.
