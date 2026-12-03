<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 37 Expert study-chain workspace

Status: ready-for-agent
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX
Blocked by: 01, 09, 12
Size: L
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

One card per stage in Expert, grouped as UX-flow requires. Each card holds its run, its knobs, its artefacts (downloads) and its out-of-date state, with readiness listing Guided's to-check items (TE2E-17-RUN-1).

## Acceptance

- Expert never shows less than Guided
- No duplicate run buttons
- Shots

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Frontend Expert results and study pages

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
