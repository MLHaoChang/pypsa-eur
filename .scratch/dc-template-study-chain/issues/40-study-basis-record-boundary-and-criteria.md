<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 40 Study-basis record: system boundary and criteria

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK B
Blocked by: none
Size: M
Wave: W0
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

One project record that holds the study basis, so every chain stage reads the same limits.

- System boundary: the point of connection, the assets in the model, the assets left out, and the grid role (island, grid-connected, or both).
- Study criteria, each with a value, unit, source and pass rule: the availability target and its metric, the ramp limit at the point of connection, power-quality limits (THD, Pst, unbalance), frequency and voltage bands, CO2 and CFE targets, and the cost basis.

Public limits come from the grid-code templates (`templates/grid_codes.py`). The record is part of the stage record (issue 01), and each stage reports which criteria it judged.

## Acceptance

- The record validates: a missing unit, source or pass rule is refused with a reason (tests)
- The template study builds a default record without user input
- Planning, adequacy, smoothing and the report read limits from the record, not from local constants (test walks each reader)
- A changed criterion changes the stage-record fingerprint
- Each criterion cites a public grid code or standard, or is marked as a user choice

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/study_chain/basis.py`, `services/reliability_goal.py`, `gridspine/templates/grid_codes.py`, `services/study_chain/record.py`

## Guided / Expert surfaces

- Guided: a short "What this study must meet" card with plain-word defaults
- Expert: full criteria table with source, pass rule and per-criterion override

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
