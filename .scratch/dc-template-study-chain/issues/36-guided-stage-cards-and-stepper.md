<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 36 Guided stage cards and stepper

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX
Blocked by: 35, 09, 12, 18
Size: L
Wave: W5
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D8
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The Hub design Guided stepper gains the eight stages: plain-language cards, a visible "next" on completion (UX-flow), "assumed" chips, status from the stage records, and opening in place (`openFlowTargetInPlace`).

## Acceptance

- Shots for each step in both themes
- Mode-aware openers
- One entry point per stage

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`pypsa-gui/frontend/src/pages/hubDesign/*`, `layout/flowNavigation.ts`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
