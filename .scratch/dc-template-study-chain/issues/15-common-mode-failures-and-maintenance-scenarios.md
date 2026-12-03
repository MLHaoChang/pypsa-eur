<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 Common-mode failures and maintenance scenarios

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 13
Size: L
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D2
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Beta-factor common-cause groups (gas supply, shared switchgear, shared cooling) in the RBD and in `mc.py`, which today has independent two-state outages only. The existing maintenance windows are coupled to failure scenarios: a failure during maintenance, and a maintenance calendar optimised away from stress months.

## Acceptance

- A common-cause group lowers N+1 availability as the beta-factor formula predicts (test)
- MC with common-cause matches the closed form on a two-unit case
- The maintenance-overlap case is counted

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/mc.py`, `copt.py`, `rbd.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
