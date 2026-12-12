<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 18 RAM views

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX
Blocked by: 14, 15, 16
Size: M
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Step 4. Guided: availability vs target, "Expected shortfall (h/yr)" (GR04-SHORTFALL-1), and the SPOFs as sentences with a fix link. Expert: RBD block table editor, FMECA grid, common-cause groups, maintenance calendar.

## Acceptance

- Shots
- Expert never shows less than Guided
- Criticality label as POLISH-PW-2

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Frontend reliability section

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

- Status sweep 2026-12-12: Partial: shortfall line (#2337), Guided reliability verdict (#2642) and SPOF sentences (#2367) landed. Left: Step 4 RAM view and Expert RBD block editor.
