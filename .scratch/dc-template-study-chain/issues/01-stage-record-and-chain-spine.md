<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Stage record and chain spine

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B
Blocked by: none
Size: M
Wave: W0
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The stage-record schema and store (section 2.2), fingerprint-based freshness, a read route and a project-meta writer, stage-status rows in project readiness.

## Acceptance

- Changing a ledger row marks downstream records out of date
- Artefacts are kept
- Schema round-trips through project export and import
- A parity test shows Guided and Expert read the same record

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/study_chain/record.py`, `services/project_meta*`, `routers/` (new `study_chain.py`), `services/adequacy/run_assumptions.py`

## Surfaces

- Guided: None directly (feeds the stepper)
- Expert: None directly

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
