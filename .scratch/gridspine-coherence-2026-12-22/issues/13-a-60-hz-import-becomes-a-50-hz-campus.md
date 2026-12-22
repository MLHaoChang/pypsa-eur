<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 13 A 60 Hz import becomes a 50 Hz campus

Status: ready-for-agent
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED: `repro/D/t2_draft.py`, `t7_excel.py`
Related: none

## What

The PSS/E frequency goes only to a sidecar; the PowerFactory frequency is not read. The campus is drafted at 50 Hz, with cable capacitance 20 % high. The draft says "50 assumed" but not that the file said 60. The Excel workbook drops the frequency too, and does not list it as not carried.

## Fix and acceptance

Both readers set the network's frequency, and the workbook carries it.

- [x] 50 and 60 Hz files of each format draft at their own frequency
- [x] A file with no frequency still reads "assumed"

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/ingest/psse_import.py:248`, `dgs_import.py`, `excel_layout.py:66`

## Comments

Plan GO, GridSpine gatekeeper, 2026-12-22. Conditions, verbatim:

1. Redraft conflict. `_planned_draft` passes the existing campus file's `f_hz` into `draft_campus`, which refuses when it differs from `meta["f_hz"]` ("state one frequency"). Nothing wrote the meta until now, so this never fired. With your change, a user who corrects `f_hz` in the campus file of an import can no longer redraft. Decide the rule and test it through the real route: an ASSUMED 60 never beats a frequency the campus file states. For a frequency the import file states, either the campus file wins with a note that names both, or the draft refuses in plain words that say what to change (not "meta['f_hz']"). This may need a small edit in `campus_electrical_service.py`; tell session_01G7qCukVcPcx6sYw9UUGQuQ, which edits another function there.
2. Assumed 60 for a RAW with an empty BASFRQ: agreed, with the marker. The draft note and the import report both say assumed, and the marker survives save, reload and the workbook round trip, so 60 never comes back as stated.
3. A file that states something other than 50 or 60 (59.94, 16.7, 0): the import still succeeds and warns with the value, and the draft never falls back to 50 silently. Test RAW and DGS.
4. DGS: a missing or blank `frnom` stays unset and drafts as "50 assumed". For grids that disagree, the warning names the grids and their values.
5. End to end, one test per format: import through the app's import path, solve, save, reload, draft. I checked that `n.meta` survives a plain `optimize` and a netCDF round trip; `services/solver/myopic.py:350` says it can be lost, so cover a myopic or rolling solve too, or show why it is safe.
6. Q1: agreed, leave `solver/island.py campus_f_hz` out. File the issue in this PR and name it in the PR body: until the first draft the island solve uses 50 Hz, then the campus uses 60. Say in it that drafting the file changes the basis `baseline.py` and `front_runner.py` record, and whether an earlier result then reads out of date.
7. The PR body lists, for one 60 Hz import, the values that move before and after: line capacitance, short circuit, a harmonic result, the frequency study.

Rule chosen for 1: the campus file's frequency always wins, and the draft's note names both. It needed no change in `campus_electrical_service.py`.
