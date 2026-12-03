<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 FMECA worksheet

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + UX
Blocked by: 13
Size: M
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Extend `fmea_sweep_runner.py` to an FMECA. Each row carries the failure mode, effect, severity, occurrence (from the RBD rates), detection and "Criticality (€ per year)" (POLISH-PW-2), plus SPOF flags from RBD cut sets and redundancy recommendations from `redundancy.py`. Export as xlsx.

## Acceptance

- Each minimal cut set of order 1 appears as a SPOF
- Criticality ranking is tested
- The workbook opens with the same rows as the UI

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/fmea_sweep_runner.py`, `rbd.py`, the results workbook

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
