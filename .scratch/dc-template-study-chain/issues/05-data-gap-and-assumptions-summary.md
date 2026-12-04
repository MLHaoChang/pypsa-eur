<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 Data-gap and assumptions summary

Status: done
Model: claude-sonnet-5-5
Model tier: sonnet
Review: GK B + UX
Blocked by: 01
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

One service merges the template ledger, `dc_assumed`, the `dc_load_profile` ledger, `run_assumptions` and the stage records' assumptions. Each row gets a stage, a provenance, a "moves the result" flag (driver test or sensitivity where available) and the fix target. It feeds a Guided card, an Expert table and a report appendix (used by 33).

## Acceptance

- No assumed value used by a run is missing from the table (test walks a template run)
- Rows sort by impact
- Each "›" link edits the real input (UX rule #1252)

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/study_chain/data_gaps.py`, `pypsa-gui/frontend/src/pages/hubDesign/cards/AssumptionsBehindResult.tsx`

## Surfaces

- Guided: "What we assumed" card
- Expert: Full table with filters

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Follow-ups

- Merge the Guided "Why this number" assumed rows into the "What we assumed" list (master had the pair; UX 40 accepted it as a follow-up).
- Link outage rate, outage basis, connection ramp and oscillation once a test writes and reads each back through its card's route.
- Remove the unused older `AssumptionsBehindResult` component and its test.
- An IT-load "Data-centre set-up" shot needs a project with an assumed `dc_load` field.
