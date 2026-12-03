<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 14 Balance of plant and protection blocks

Status: ready-for-agent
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
