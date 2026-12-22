<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Before and after on the nine templates, and state of issues 24 and 23

Written 22 December 2026 for the next builder. Branch `claude/one-connection-checks`, no PR yet.

## How to run

1. `solve9.py <worktree> <template> <out>` per template. Eight took about 10 minutes together, three at a time. The concentrator was still running after 20 minutes at a gap of 0.11 % (time limit 3,000 s) and was stopped.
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

Done: the field in the API, the app, the chat attribute list and the guide; the campus form; the scorecard's words; the invested campus keeps `pypsa_names`; the hybrid plant's template sets the field.

Built on a recommendation that GK GridSpine (9) has not answered yet (message sent 22 December):

- While two opposite links do not say whether they are one connection, **every** case of the outage check reads `not_judged`, not only the two halves. The flow splits over the two in every case, so a unit outage "fails" on a 20 MW half or "passes" on half the flow.
- `transformer_loading` then reads `unknown`, as is and with measures, in both compliance tables (`_loading_not_judged` in `campus_study.py`; the reason travels in the run's manifest under `unstated_connections`, written only when there is one).

The chat attribute list has an owner-set limit of 5,200 characters. It stands at 5,199: I shortened its introduction instead of raising the limit.

Tests that passed: `test_one_connection.py` 38; `test_grid_readiness_gc03.py`, `test_eh_ipp.py`, `test_physical_connection_field.py`, `test_asset_schema_*`, `test_catalogue_*`, all of each file; frontend type check; 659 frontend tests, of which two timed out under load and passed when run alone.

Left:

1. GK's answer to the two points, UX (65)'s answer on the words and on the group (General or Electrical).
2. `scripts/coord/prepush.sh`: **not run**. `tests/gridspine/test_campus_run_pin.py`, `test_campus_invest.py` and `test_carries_hour.py`: not run since the last change.
3. Mutants, not finished: `producers/campus.py`, `drivers/campus_study.py`, `ingest/campus.py` against `test_one_connection.py`; `static/loadflow.py` against `test_carries_hour.py`; `grid_readiness.py` against `test_grid_readiness_gc03.py`; `--base` the "before" commit.
4. The other five templates.
5. PR after #3074 and #3075 are on master.

## Conditions of issue 24 compared with the branch

1 same two buses, else refused by name: done. 2 size per direction, then the larger: done. 3 leads back to every link: done; every other reader of `pypsa_name` looks up units, not cables. 4 old projects: done, see above. 5 counted once, and a changed field makes the campus out of date: done, by the results' network fingerprint and by the refusal of a run.

## Issue 23: plan, nothing written (empty branch `claude/control-strategy-reason`, not pushed)

It does not need 24, so it can branch from master.

- `control_strategy.proposal()`: no strength table, no record and no manifest: `not_run`. Then manifest missing: `unknown`; changed: `stale`; only then the recorded reason, new state `not_evaluated`: the note in `STRENGTH_META` (open connection), "The grid-strength study failed: ..." from `STRENGTH_ERROR`, or "no grid-strength results; run again" for a run that has neither.
- `_strength`: smallest value over `sk_intact_mva` and `sk_worst_mva`. The intact value alone counts only where `sk_worst_mva` is empty **and** `islanding_outages` (a text such as `['GRID-HUB-1']`) names an outage; a ledger line names that outage. Older test tables have no `sk_intact_mva` column: as today.
- Data centre: IT_BUS has a finite worst case and one outage that cuts it off, DC_MV-IT_BUS-1. It must stay as it is.
- Words: `controlStrategyWords.ts` (new state, shows the reason), its type in `campusElectrical.ts`, the tool text in `campus_control_strategy.py`. `ControlChapter.tsx` and `results_displayed.py` line 856 hide the chapter only for `not_run`, so it would appear for the microgrid with the reason: ask UX.
- `views_grid.py:397`, named in the issue, is the grid-forming settings view, which has its own `not_run`; I found no control-strategy view there.
