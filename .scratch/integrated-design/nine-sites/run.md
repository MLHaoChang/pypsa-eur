<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Before and after on the nine templates, and state of issues 24 and 23

Written 22 December 2026 for the next builder. Branch `claude/one-connection-checks`, no PR yet.

## How to run

1. `solve9.py <worktree> <template> <out>` per template, with `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`. The ids: `eh_datacenter`, `eh_h2_hub`, `eh_microgrid`, `eh_ipp_hybrid`, each of the first three also with `_staged`, `eh_ammonia_staged`, `eh_concentrator_staged`. `NINE_GAP=0.005` loosens the gap (0.5 %) for the concentrator: name it in the table. Eight took about 10 minutes together, three at a time. The concentrator was still running after 20 minutes at a gap of 0.11 % (time limit 3,000 s) and was stopped.
2. Copy `nine_sites.py` to `pypsa-gui/backend/tests/test_zz_nine.py` in a "before" worktree and in the branch, set `NINE_IN` and `NINE_OUT`, run `pytest -k "<template>]"` with `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, delete the copy. The hybrid plant's solved file already carries the field; the code before the change ignores it.
3. `table.py <folder> after`, with the results in `<folder>/base` and `<folder>/after`.

"Before" is master 05ac647b with #3074 (a4edf2ae, by way of 3448b283) and #3075 (2bc57b06) merged.

## Results so far (four of nine)

| Template | Outage check | Control strategy | Reactive power | Transformer loading |
|---|---|---|---|---|
| Data centre | 5 of 16 fail, unchanged | ready, unchanged | pass | pass |
| Hydrogen hub | 2 of 12 fail, unchanged | incomplete at HUB, unchanged (issue 23) | pass | pass |
| Microgrid | 4 of 18 fail, unchanged (issue 25) | not_run, unchanged (issue 23) | pass | pass |
| Hybrid plant | **error, now 2 of 8 fail**: the loss of its one cable, at maximum import and at maximum export | **not_run, now incomplete at POI** (single connection, issue 23) | pass (issue 26) | no transformer |

Not run: the three staged data-centre, hydrogen and microgrid sites, ammonia, concentrator.

## Issue 24: state

**PR 1, `claude/one-connection-checks`** (this branch), conditions 1 to 6, part B and the first half of 7. Built, no PR, no OKs:

- A case of the outage check that would pass reads `not_judged`, a fail stays a fail; both say why in `note`. Also for an imported list. The summary has `not_judged` (a count) and `unstated_connections` (`reason`, `links`), only with such a pair.
- `transformer_loading`, `campus_voltage`, `pcc_reactive`, `pcc_q_band`, `pcc_power_factor`: a pass becomes unknown, a fail stays with the reason (`_compliance_not_judged`). `pcc_voltage` stays: the compliance table is always calculated with the grid source at that bus. `switchgear` stays, with a sentence.
- `campus_study.run_unstated` is the one function every stage asks (condition 10). A run from before the field reads out of date (`unstated_not_recorded`, in `_stale`), and its outage check does not pass on the scorecard.
- GK's case at 110 and 20 kV: not judged / fail / pass, as its conditions say.
- UX's texts, the suggested texts of the field (datalist), the read-only line in the campus form, "Go to field" on the scorecard row (one link, Expert only; not "Links >" with Back). The shots are not made.

The PR body must name what still passes wrongly until PR 2: grid strength, the sizing table's "adequate", purchases for a half.

**PR 2, `claude/one-connection-sizing`**, stacked on PR 1, WIP, conditions 7 to 9. Code is there, its own tests are **not written**:

- sizing table: `adequate` empty and a `note`; neither investment method buys for the group or the cable (`not_judged` in `select_assets`, `select_assets_milp`), the reason is in `unresolved`;
- strength: fault levels, ratios and bands empty, reason in the note and the summary.
- Open: the reason in the control strategy's `incomplete` text; condition 9, a test per reader that unknown / not judged is no pass and no lost row (`run_actions.CONTINGENCY_CHECKS`, `grid_readiness` counts near line 3286, `results_workbook/views_grid.py` near 272, `AfterRunChecks.tsx`, `chapters.ts`, reports); a MILP run; release note.
- To ask GK: do the voltage-stability margins and the voltage-control screen fall under condition 6? They use the campus with both halves; nothing is built for them.

## Tests

Passed on this branch: `test_one_connection.py` 50, frontend type check, `PropertiesPanel.linkEditRequest` and `CampusFileForm`, `test_grid_readiness_gc03.py`, `test_asset_schema_attrs_doc.py`, `test_asset_schema_fields.py`, `test_physical_connection_field.py`, `test_catalogue_model_names.py`, and the first 26 of 71 selected files of `tests/gridspine` (alphabetical, no failure).
Not run, or not on the final code: `test_campus_electrical_service.py`, `test_campus_planning_strength_stage.py` (the tree changed under it), the rest of `tests/gridspine` including `test_campus_invest.py`, `prepush.sh`, `affected-tests.py`, mutants (`producers/campus.py`, `drivers/campus_study.py`, `ingest/campus.py`, `static/loadflow.py`, `grid_readiness.py`; `--base` a merge of #3074 and #3075).

GridSpine 02 (session_01G7qCunBzYyJzVrXyLNwniq) merges campus files by `pypsa_name`; whoever lands second teaches its merge the list `pypsa_names`.

## Conditions of issue 24 compared with the branch

1 same two buses, else refused by name: done. 2 size per direction, then the larger: done. 3 leads back to every link: done; every other reader of `pypsa_name` looks up units, not cables. 4 old projects: widened by condition 6, see above. 5 counted once, and a changed field makes the campus out of date: done, by the results' network fingerprint and by the refusal of a run.

## Issue 23: plan, nothing written (empty branch `claude/control-strategy-reason`, not pushed)

It does not need 24, so it can branch from master.

- `control_strategy.proposal()`: no strength table, no record and no manifest: `not_run`. Then manifest missing: `unknown`; changed: `stale`; only then the recorded reason, new state `not_evaluated`: the note in `STRENGTH_META` (open connection), "The grid-strength study failed: ..." from `STRENGTH_ERROR`, or "no grid-strength results; run again" for a run that has neither.
- `_strength`: smallest value over `sk_intact_mva` and `sk_worst_mva`. The intact value alone counts only where `sk_worst_mva` is empty **and** `islanding_outages` (a text such as `['GRID-HUB-1']`) names an outage; a ledger line names that outage. Older test tables have no `sk_intact_mva` column: as today.
- Data centre: IT_BUS has a finite worst case and one outage that cuts it off, DC_MV-IT_BUS-1. It must stay as it is.
- Words: `controlStrategyWords.ts` (new state, shows the reason), its type in `campusElectrical.ts`, the tool text in `campus_control_strategy.py`. `ControlChapter.tsx` and `results_displayed.py` line 856 hide the chapter only for `not_run`, so it would appear for the microgrid with the reason: ask UX.
- `views_grid.py:397`, named in the issue, is the grid-forming settings view, which has its own `not_run`; I found no control-strategy view there.
