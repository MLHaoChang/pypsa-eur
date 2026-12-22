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

- [ ] 50 and 60 Hz files of each format draft at their own frequency
- [ ] A file with no frequency still reads "assumed"

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/ingest/psse_import.py:248`, `dgs_import.py`, `excel_layout.py:66`
