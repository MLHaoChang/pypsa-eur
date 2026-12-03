<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 14 Balance of plant and protection blocks

Status: done
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 13
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Library rows and RBD blocks for step-up transformers, MV switchgear, fuel supply (gas line, on-site storage), cooling plant, controls/SCADA, and protection failure-to-trip and spurious-trip. Defaults are marked assumed and come from public generic failure-rate sources only.

## Acceptance

- Each block's rate and repair time has a source
- Adding a protection block changes system availability as its closed form predicts

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Library pack, `services/adequacy/rbd.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

**GK A (43) plan verdict, 2026-12-03: GO, one PR, with these conditions** (carried by GK A (44)):

- C1 (no double count). Where the network already has an explicit transformer, line or switchgear element for a unit or the site (13 already credits feeders and transformers), use that element and don't add a library block for the same plant. Test a network with an explicit step-up transformer: one block, not two.
- C2 (honest labels). Every library row is "assumed" with its public source (IEEE 493, EGIG, Billinton & Allan) or "engineering judgement". The rows used are carried into RBDModel.assumptions, and the System row's note says BoP and protection values are assumed. The 336 h no-spare transformer MTTR and the 10 km gas lateral are named.
- C3 (conservative, provably). The fuel-pool k-of-n threshold min(demand, pool MW) is never optimistic. Add a test on a small case comparing it with brute-force enumeration (pool ≤ exact), plus the template-exact case. Shared-fuel exact conditioning stays issue 55.
- C4 (units). λ derived from q via λ = 8760·q/((1−q)·MTTR) names its hour-year convention in the docstring, and the hourly-assumption audit passes. The fail-to-trip rate p·Σλ is checked by hand on a 3-component tree, as planned. Assumed-failed leaves (q=1) are skipped and listed.
- C5 (validation). bop_component overrides are Finite, with λ ≥ 0, MTTR > 0 and p in [0, 1], and k-of-n with k ≤ n. An unknown kind is refused by name.
- C6 (the switch). balance_of_plant=False reproduces 13's diagram and value exactly (0.994770877718067), as a pin test. The template value with BoP is pinned with a before/after in the PR body.
- C7 (mutants). Run mutants.py on bop.py and list the survivors. The q formula, the FTT rate, the pool threshold, the series insertion of each root block and the C1 dedupe must each be killed.
- Topology comes from tags and voltage, never names. Public SAGC and generic engineering only (SAGC-1).
