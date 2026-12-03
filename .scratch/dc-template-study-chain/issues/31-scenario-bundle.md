<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 31 Scenario bundle

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B
Blocked by: 01, 11
Size: L
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D7
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Section 2.3. It creates three forks from the stress bundle (or user-named ones), runs the chain per fork as a durable task, and compares them. Ledger edits on the base propagate, and fork overrides are kept.

## Acceptance

- An edit on the base marks all three out of date
- Per-fork overrides survive
- The comparison table reads the forks' own records

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/study/forks.py`, `option_ranking.py`, `services/study_chain/bundle.py`

## Surfaces

- Guided: "Three futures" step inside step 5 or 6 (one entry point)
- Expert: The bundle manager

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
