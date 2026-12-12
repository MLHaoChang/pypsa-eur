<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19 Four-stage BESS sizing

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 04, 07, 17
Size: L
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

One orchestrated sequence with one result table, run inside the sizing loop:

1. power, from `envelope_floors`/07 requirements and `split_storage`;
2. energy, from autonomy, ride-through and shifting;
3. inverter MVA, from `pcs_statcom.py` with the Q need at the POC;
4. availability, from `dc_backup.size_bess` string redundancy and the 17 availability.

Each stage states its binding driver.

## Acceptance

- Every stage's result is no lower than its own driver (tests)
- The table names the binding stage per quantity
- Load-side and generation-side units (04) are sized separately
- Adds its typed chat read tool over the BESS requirement table (DC chain 38 ruling, GK B (95))

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/adequacy/bess_four_stage.py`, `sizing_loop.py`, `dc_backup.py`, `pcs_statcom.py`, `split_storage.py`

## Surfaces

- Guided: "Battery size and why" rows
- Expert: The full table and drivers

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
