<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 30 Dynamics step views

Status: ready-for-agent; partly done (#2835, #2851), checked 2026-12-30; left: Case files can be downloaded and some grid results uploaded and judged, but the dynamics step does not show the design changes made, the case-to-change table, or a 'not run yet' limitation in the report.
Model: claude-sonnet-5-5
Model tier: sonnet
Review: UX
Blocked by: 29, ../../dc-template-review-2026-11-24/issues/10-control-choice-in-pscad-and-dgs.md
Size: M
Wave: W7
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D1, DC-CHAIN-D8
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Step 7. Guided: download the packs, upload the results, show the verdict and the cuts made, or "Not run in PSS/E or PSCAD yet" as a disclosed limitation that the report carries. Expert: case list, manifests, channels, judgments, cut mapping.

## Acceptance

- Shots
- Back pills per review-ux
- No raw engine ids outside Source columns

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

Frontend compliance and study-chain cards

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
