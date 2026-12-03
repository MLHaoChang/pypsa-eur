<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 33 Report chapters: method, inputs, load and RAM

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: GK B + GK A (numbers)
Blocked by: 01, 05, 07, 16
Size: L
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

New chapters in `services/reports/chapters.py`, following the existing payload, table and disclosures pattern: method and stage pipeline, inputs and assumptions (from 05), high-resolution load and BESS requirements (07), time base and fidelity (10, 12), RAM (RBD, FMECA, SPOFs), and limitations (auto-listed from skipped or not-run stages and assumed rows). The PDF goes through `pdf.py`.

## Acceptance

- Each chapter states "not established" when its source is missing
- `number_audit.py` passes
- Parity with the UI figures

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/reports/chapters.py`, `assemble.py`, `default_template.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
