<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 Normal and emergency co-optimisation

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 22, 23
Size: L
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A two-stage problem on shared capacities. The normal dispatch runs on the time base, and corrective dispatch runs under each contingency scenario: grid loss, largest-unit trip, fuel interruption, common-cause group from 15, each weighted by frequency. The output is lifecycle cost and availability per mode. Emergency mode is no longer only a re-solve on fixed capacities.

## Acceptance

- Capacities chosen with emergency scenarios cover each scenario's critical load (test)
- The per-mode cost split adds up
- A contingency without a feasible corrective dispatch counts expected shortfall

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/solver/contingency_dispatch.py`, `operational.py`, `island.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** No PR yet. Missing: `services/solver/contingency_dispatch.py` (two-stage normal plus emergency co-optimisation), the per-mode cost split, and expected shortfall for infeasible contingencies.
