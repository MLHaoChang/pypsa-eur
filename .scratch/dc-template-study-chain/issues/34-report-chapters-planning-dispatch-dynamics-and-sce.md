<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 34 Report chapters: planning, dispatch, dynamics and scenarios

Status: ready-for-agent; partly done (#2927), checked 2026-12-30; left: The report still has no chapters for the mix comparison, outage dispatch modes, carbon-free matching, dynamics verdicts or the three-futures comparison.
Model: claude-sonnet-5-5
Model tier: sonnet
Review: GK B + GK A
Blocked by: 21, 26, 29, 31
Size: L
Wave: W7
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The mix comparison and 4-stage BESS, the dispatch modes and contingencies, CFE, the dynamics judgments and resulting cuts (or the external-tool limitation), and the three-scenario comparison with feedback history.

## Acceptance

- As 33
- The scenario chapter reads each fork's own solve (TE2E-30-1 rule)

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

As 33

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
