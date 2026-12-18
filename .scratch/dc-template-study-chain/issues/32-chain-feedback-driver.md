<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 32 Chain feedback driver

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B
Blocked by: 01, 17, 25
Size: L
Wave: W3
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The outer loop: plan, RAM check, dispatch check, then cuts and re-plan until settled or the budget ends. It runs as one durable task with stage x of N and elapsed time (TE2E-17-RUN-1), writes every round into the stage records, and accepts external cuts (29).

## Acceptance

- It converges on the template within the budget
- A cost drop between rounds is flagged
- A stopped run keeps the finished rounds

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/study_chain/feedback.py`, `sizing_loop.py`, `harness` durable tasks

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

**2026-12-18 audit (still open).** No PR yet. Missing: `services/study_chain/feedback.py` (plan, RAM and dispatch outer loop), the cost-drop flag between rounds, keeping finished rounds on a stopped run, convergence on the template, per-round stage records.
