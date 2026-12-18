<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 39 Reference study, end to end, in both modes

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + GK B + UX
Blocked by: 30, 34, 36, 37, 38, 51
Size: L
Wave: W8
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A reference DC study on the template's illustrative numbers. It runs stages 1–8 and the three-scenario bundle once through the Guided workflow (recorded run, scripted approvals) and once through Expert routes. It asserts identical stage-record fingerprints and artefacts and the same report figures. It joins the scheduled full-mode journey (TE31-CI-1).

## Acceptance

- Both runs green
- Artefact parity test
- The PDF is generated with every chapter established or disclosed
- The runtime is recorded

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`tests/` (new `test_dc_study_chain_e2e.py`), the template-e2e journey, Playwright journeys

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
