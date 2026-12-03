<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 45 BESS degradation and cycling into lifecycle cost

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 44
Size: S
Wave: W1
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Equivalent full cycles and depth of discharge from the dispatch result drive a degradation model. Degradation sets the capacity fade, the year the BESS is replaced, and the replacement cost in the lifecycle-cost metric (issue 44).

## Acceptance

- A fixed cycling profile gives the expected fade and replacement year (hand-computed test)
- Deeper cycling shortens life, shallower cycling lengthens it (monotonic test)
- The replacement cost reaches the lifecycle total
- Degradation parameters have a source and are shown in the ledger
- Existing replacement tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/finance/replacements.py`, `services/finance/case.py`, `solver/storage_inventory.py`

## Guided / Expert surfaces

- Guided: one line, "battery replaced in year N"
- Expert: cycles, depth of discharge and fade by year

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
