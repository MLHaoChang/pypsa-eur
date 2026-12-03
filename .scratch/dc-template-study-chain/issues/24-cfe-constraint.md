<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 CFE constraint

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + UX
Blocked by: none
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D6
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

An hourly-matched carbon-free-energy share as an LP constraint (per owner decision DC-CHAIN-D6), using `cfe_score.py`'s definition so that the constraint and the reported score agree. It sits next to the existing `renewable_fraction` and CO2 cap (DC 02).

## Acceptance

- A parity test between the constrained share and `compute_cfe_score`
- Infeasibility gives a refusal that names the target
- A Guided goal chip exists

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/solver/cfe_constraint.py`, `services/results/cfe_score.py`, `goalCardWords.ts`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
