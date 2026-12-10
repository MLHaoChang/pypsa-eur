<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A kept run out of date exports from its own solve snapshot

Status: in-progress
Review: GK B, UX
Size: S
Source: owner decision RPT-09-SNAP-1 (follow-up of reports 09)
Confidentiality: SAGC-1. Generic engineering only.

## What

After a value edit keeps the last run's dispatch (provenance-graph 13), the results workbook refuses with
409 `results_workbook_stale` and offers nothing: "Run again to export the workbook". The run's own network
is kept as its solve snapshot (provenance-graph 14, `services/solve_snapshot.py`), so the last run can be
exported as it was solved, labelled out of date, without recombining the kept dispatch with edited inputs
(PG13-STALE-1).

## Done when

- With a snapshot of the kept run, the 409 carries `stored_export: True` and the out-of-date sentence, and
  `stored=true` builds the workbook from the snapshot (its network, solver config and state).
- The workbook's About sheet says the export is out of date.
- The picker's listing (`/results/workbook/views`) gives the same sentence in `blocked`, and
  `stored_export: true`; the Exports tab offers "Export the last run" with it.
- Without a snapshot (a project saved before snapshots were kept) the 409 is unchanged, with no flag.
- Tests pin each of these.

## Where

`pypsa-gui/backend/routers/results.py` `_get_results_workbook` (the kept-run 409) and
`_get_results_workbook_views` (`blocked`); tests in `pypsa-gui/backend/tests/test_results_workbook.py`.
