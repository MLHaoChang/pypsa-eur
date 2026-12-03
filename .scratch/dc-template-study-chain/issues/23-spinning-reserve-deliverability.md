<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 Spinning reserve deliverability

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 22, 04
Size: M
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Reserve products (fast at 10 s, spinning at 10 min) with deliverability. Unit ramp limits the delivered reserve, and BESS reserve is limited by SOC over the product's duration and by PCS headroom, applied by role (04). This extends `operating_reserve.py`.

## Acceptance

- BESS at low SOC contributes no more than SOC divided by duration (test)
- A unit's reserve is no more than its ramp × time

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/solver/operating_reserve.py`, `scuc.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
