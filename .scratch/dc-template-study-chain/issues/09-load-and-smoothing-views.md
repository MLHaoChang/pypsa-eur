<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 Load and smoothing views

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX + GK B
Blocked by: 07
Size: M
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The step-2 cards. Guided: one zoom chart of raw vs smoothed with the BESS power under it, plus the requirements rows. Expert: all 06 and 07 settings, window picker, downloads.

## Acceptance

- Shots in both modes and themes
- One entry point
- "›" next to step 3

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`pypsa-gui/frontend/src/pages/hubDesign/cards/DcLoadForm.tsx`, a new `LoadSmoothingCard.tsx`, the chart kit

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

Coordinator decision (2026-12-15): 09 ships read-only. PR1 adds the read routes (state, one window, the hourly schedule CSV; the connection ramp is resolved on the server, `grid_readiness.connection_ramp`). PR2 adds `LoadSmoothingCard.tsx`: the chart, requirement rows, window picker, settings read from the stored run, CSV downloads and "Next: Time base ›". The "Generate the load profile" button and Expert edits that mark the run out of date move to 06b.
