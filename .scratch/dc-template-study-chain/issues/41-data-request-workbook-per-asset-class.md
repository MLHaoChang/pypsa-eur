<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 41 Data-request workbook per asset class

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: GK B + UX
Blocked by: 05
Size: M
Wave: W2
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Export a data-request workbook from the assumptions ledger, one sheet per asset class: generation, BESS and PCS, fuel cell, PV, load, and reliability data. Each sheet lists required and optional fields with units and validation ranges.

The filled workbook is read back. Every value carries provenance (for example "client-supplied", "datasheet", "assumed") and a status, and it flows into the data-gap table (issue 05). It builds on the existing Excel input workbook (`gridspine/ingest/excel_*.py`) and does not add a second format.

## Acceptance

- Export then re-import a template workbook gives the same ledger (round-trip test)
- An out-of-range value is rejected with the cell and the allowed range
- A supplied value shows its provenance in the data-gap table and removes the matching assumed row
- Unfilled required fields stay listed as gaps
- The existing Excel import tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/ingest/excel_layout.py`, `excel_import.py`, `services/run_intake.py`, `services/study_chain/data_gaps.py`, new `services/study_chain/data_request.py`

## Guided / Expert surfaces

- Guided: "Download request list" and "Upload answers" on the data-gap card
- Expert: per-sheet field list, validation ranges and read-back log

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
