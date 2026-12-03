<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 12 Time-base fidelity view

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX
Blocked by: 10, 11
Size: M
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Step 3. Guided: "12 days stand in for the year" with a fidelity score and the three stress cases in plain words. Expert: duration curves (288 vs 8760), error per metric, the members' traces.

## Acceptance

- Shots
- Error figures are read from the backend, not recomputed

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Frontend, reusing the RP-12 compare view

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
