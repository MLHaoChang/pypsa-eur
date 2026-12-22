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

## State, 22 December, 14:55 UTC (read this first; it replaces what differs below)

No PR is open; #3074 and #3075 were not merged at 14:55. The code review skill ran on both branches (standards and spec); its findings are fixed or listed here. `mutants.py`, `prepush.sh`, PR 1's pictures and the PR bodies are left on both.

**PR 1, `claude/one-connection-checks`, code at 3b6ef945.** Fixed after the review, each with a test:

- A link that runs only backwards (`p_max_pu` 0, `p_min_pu` below 0, fixed or as a series) counts in the direction it carries power, for the pair and for the rating of a stated connection. Before, the gatekeeper's 110 kV case passed with such an export link.
- A cable or transformer without a project name is matched by its two buses (`_branches` in `producers/campus.py`).
- `run_actions.contingency` takes no pass from a run from before the pair was looked for.
- The recorded Link payload (`asset_schema_payload_pre_catalogue.json` and its digest) follows the new help text; two tests failed before.

For the body: `cable_loading` in the invested table still passes on two halves until PR 2, besides the list under 13:45. `size_campus` called directly on an old run whose project file has changed since still passes; the app prepares first and marks it out of date. `attrs_doc.py` shortens two sentences to stay within its length limit. The issue's `site_facts.py` does not exist on this branch. "Grid cable" and "grid cable" are two texts.

Tests on 3b6ef945: `test_one_connection.py` (58), `test_run_profile_datacenter_staged`, `..._shipped_campus`, `test_dgs_extras_fields`, `test_catalogue_legacy_schema_pin` and four campus files passed. `tests-left-pr1.txt` is what is left, files that read changed modules first. Slow ones: `test_campus_background_harmonics` (over 8 minutes), `test_campus_electrical_milp_job` and `test_campus_electrical_ic_source` (6 to 7). `run_queue.py` runs them.

**PR 2, `claude/one-connection-sizing`, code at 08e14735, PR 1 merged in.** Fixed after the review:

- `cable_loading` is unknown when a cable may be half a connection; such a cable is an open need at any loading and none of its renewals is priced.
- Compensation (`_reactive_not_judged`): "not needed" is an open need, a purchase stays with the note; the equipment schedule the same. This is option A of a question to GK GridSpine (12), not answered yet; B was: size and buy none.
- The state gives the bare reason (`not_judged` on a row, `open_links` on the filter design, `_links_reason`), so no screen takes a sentence apart. The investment section lists needs that are not judged in a box of their own, without a price.
- The sub-synchronous row names the links and the field; the workbook counts unknown checks with the assets.

Left as it is: the compensation line of the sizing block still shows 0 Mvar as drawn; the workbook's capex total does not say that the pair is left out; in the schedule `not_judged` replaces an earlier flag of the pair's row.

Tests on 08e14735: `test_one_connection_screen_rows`, `test_one_connection_readers`, `test_one_connection_sizing -k halves`, four frontend files (164) and the type check passed. Run the rest of `test_one_connection_sizing.py`, `test_one_connection_screens.py` and all of `tests-left-pr2.txt`.

Pictures: all of `shots/24-sizing` that show the investment section, the after-run card or the filter block are older than these changes; take them again, with the control state. UX (68) was told to wait for them.

**Others.** GK GridSpine is now (12), session_01G7qCujzn3gxLA6b6KvCYQb; it has the question and PR 1's changes. UX (68) has PR 1's text change. The Merge lead tells the builder when #3074 and #3075 land; it, GridSpine 02, issue 23, issue 26 and the interest rate session were told the id of session (8), so tell them the new one. The money year builder did not write.

## State, 22 December, 14:20 UTC (older)

No PR is open. Both branches are pushed; `prepush.sh`, `mutants.py` and the code review skill have not run on either.

**PR 1, `claude/one-connection-checks`.** Open it once #3074 (5a23b053) and #3075 (2bc57b06) are on master (both open at 13:52). Two code changes today, in `campus_study.py`:

- UX (67): one sentence in both PRs, "The split of the flow over two links may be the only cause: <reason>".
- `_compliance_not_judged`: the row's own figures follow "As drawn: ", and an unjudged row no longer says "passes within the solver tolerance ...". Found in the pictures; UX and the gatekeeper have not seen it.

Tests, on a06ab39d, before those two changes: all files of `tests/gridspine` that were left ran; all pass but `test_packaging.py` (2 of its 3 tests), because this machine's Python does not have gridspine installed; CI has it. After the changes only `test_one_connection.py -k loading` ran (4 passed): run the whole file. Backend: 2 of 193 ran and passed (`test_campus_control_settings_sheet`, `test_campus_contingency_list`); the other 191 are in `tests-left-pr1.txt`, start them with `run_tests.py`. `test_campus_background_harmonics.py` was stopped after 8 minutes, not failed.

Left: those tests, mutants, pictures for UX (the field in the properties panel, the scorecard rows `planning_criteria` and `campus_scr`, the compliance table), code review, `prepush.sh`, the PR body with what can still pass wrongly until PR 2 (listed below).

**PR 2, `claude/one-connection-sizing`** contains PR 1's branch. Built and tested today:

- Harmonic scan table: only "clear" shows as pass, "flag" as a warning, everything else as "Not judged"; the heading counts them. The same pattern in the other tables: none found (all of `Campus*.tsx`, the scorecard and the results tabs were searched).
- UX's texts: the equipment schedule's chip and its total ("Without N items that have no price", compensation of 0 Mvar not counted), the filter block (names the links), the after-run card (one short line per row, the full reason once below), the sizing table.
- `test_campus_series_capacitors`, `test_campus_torsional_modes` and `test_ssti_band_limits` failed since f4e64f94: their campuses have no prepared run, so `run_unstated` found no manifest. Two test helpers now say that the campus has no such links; no assertion changed; 218 passed.
- Pictures in `shots/24-sizing` (`up.sh <worktree>` seeds the gatekeeper's case, runs the real study and starts the app; `shoot.mjs expert|guided light|dark`). In the transformer table the "not judged" row is a copy of the run's one row, changed in the browser. Not shown to UX yet. Missing: the control state.

Of the named files, `test_voltage_control`, `test_campus_voltage_stability`, `test_one_connection*` in gridspine, the five campus stages, `test_dc_load_smoothing_routes` and `test_equipment_schedule*` passed on f4e64f94, before today's changes. To run, first the `test_grid_readiness_*`, `test_load_smoothing*`, `test_torsional_bands`, `test_grid_compliance_ssti_source`, `test_one_connection_readers` and `test_one_connection_screen_rows`; then all in `tests-left-pr2.txt` (in PR 2's branch). Then mutants, code review, `prepush.sh`, the body.

**Others.** GK GridSpine is now (11), session_01G7qCumvtCyjPtUgEFCyGuu. GridSpine 02 (session_01G7qCuj9ozngtj74JpwBhQU) merges campus files in `gridspine/producers/campus_merge.py` (`_key`, `_by_key`, `_name`, `known`, `open_ties`, `legacy_record`); whoever lands second teaches it `pypsa_names`, matching on any shared name.

## State, 22 December, 13:55 UTC (older)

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
