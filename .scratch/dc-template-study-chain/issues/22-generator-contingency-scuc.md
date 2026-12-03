<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 22 Generator-contingency SCUC

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02
Size: L
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D4
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A security-constrained UC on the committable fleet, alongside the branch-only SCLOPF. For each credible generator contingency (the largest unit, the largest BESS string, the grid import), the post-contingency reserve and BESS response must cover the loss within the response time.

## Acceptance

- A test case where plain UC commits too little and SCUC commits one more unit
- The contingency list is editable
- Runtime is reported

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/solver/scuc.py`, `process_uc.py`, `operational.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
