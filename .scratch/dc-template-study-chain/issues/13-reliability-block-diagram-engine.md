<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 13 Reliability-block diagram engine

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: none
Size: L
Wave: W0
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D2
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A modular RBD with series, parallel, k-of-n and standby blocks, built from the network tags. The blocks cover generation units, BESS strings and PCS, PV, the grid interface (transformer, POC breaker) and BoP placeholders. It computes steady-state availability in closed form and cross-checks against the `mc.py` sequential MC.

## Acceptance

- Textbook cases (2-of-3, standby with a switch failure) match their closed forms (tests)
- The template RBD builds without user input
- The MC and closed form agree within the MC confidence band

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/adequacy/rbd.py`, `services/adequacy/mc.py`

## Surfaces

- Guided: None (feeds 18)
- Expert: The RBD table

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
