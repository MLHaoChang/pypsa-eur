<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 13 Reliability-block diagram engine

Status: done (#2311)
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

## Comments

**GK A (42) plan verdict, 2026-12-03: GO with conditions** (carried by GK A (43)):

- C1 (blocking): unknown reliability fails closed (#1729 R2). A missing q or MTTR on a supply path is taken as failed (q = 1) and flagged.
- C2: topology comes from tags and topology, never names. The site is the `eh_critical` buses. A branch counts only with a rating above 0. Grid supply is capped by its `grid_import` link. The existing site and import helpers are reused. Lines and transformers on the path are series elements with their own q.
- C3: the `mc.py` refactor is byte-identical, pinned by a digest. `sample_unit_states` shares `sample_capacity`'s CRN stream draw for draw.
- C4: capacity k-of-n is an exact DP with a stated literal tolerance, checked by brute force (n = 6, unequal MW, threshold on an exact sum).
- C5: a repeated leaf is refused by name. The independence and cold-standby assumptions are stated. Shared components are a follow-up issue (53).
- C6: the standby closed form is checked against a null-space solve for asymmetric units. The MTTR floor at 1 h is tested with a literal.
- C7: the MC agrees within the 95 % band at a fixed seed, with a negative control.
- C8: mutants on `rbd.py`, with the survivors listed.

**GK A (43) review of #2311 at 8a6576ae: NOT OK, then fixed.**

- R1: a static `p_max_pu` is folded as COPT folds it. Units flagged as outages-in-`p_max_pu` are not credited.
- R2: a test with a non-representable threshold.
- R3: `assumed_failed` reaches the model and the System row.
- R4: block capacities are validated.
- R5: this note.
- N1: a hot-pair negative control.
- N2: zero-rated feeders are listed.
- N3: the peak is the stored `p_set`, with no solver load scaling; the docstring says so.
