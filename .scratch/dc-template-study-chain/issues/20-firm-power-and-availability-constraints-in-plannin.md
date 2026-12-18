<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 Firm power and availability constraints in planning

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02, 03, 17
Size: M
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The firm-capacity rule (the largest-unit or N-k loss covered by the rest plus BESS for its duration) and the availability target as planning constraints. The CCGT and fuel cell take part, and CAPEX, OPEX and total cost are split per technology.

## Acceptance

- The template plan meets firm power after the largest-unit trip (test)
- The cost split adds up to the objective

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

The availability figure is the agreed metric from issue 43: import it from `services/study_chain/availability.py` (`AGREED_METRIC`, `lole_hours`, `eue_mwh` and the inverses); `tests/test_study_chain_availability.py` fails on a second definition.

`services/solver/island.py`, extendables, finance

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** No PR yet. Missing: firm-capacity and availability constraints in the planning model (`island.py` has none), the per-technology CAPEX/OPEX/cost split summing to the objective, and the template test after a largest-unit trip.
