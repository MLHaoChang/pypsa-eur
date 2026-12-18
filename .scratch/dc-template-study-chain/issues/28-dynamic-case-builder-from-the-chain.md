<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 Dynamic case builder from the chain

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 07, 26, 47, 48, 50, ../../grid-compliance/issues/04e-campus-declares-its-plant.md
Size: M
Wave: W5
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The pack case list is generated from chain artefacts:

- the worst sub-second load step and the oscillation windows (from 06 and 07);
- the contingency events from 26 (largest-unit trip, grid loss into island);
- the fault cases from the grid-readiness profile.

Each case carries the dispatch point it starts from. The case list feeds the system-event cases (47), the dynamic models (48) and the EMT export (50). Those issues write the packs; this builder decides which cases exist and what each one needs.

## Acceptance

- Every case names its source artefact
- The packs carry the chain fingerprint
- Every generated case has the events, models and channels its judgment (49) needs (test walks each case against the judge's requirements)
- The existing pack tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/handoff/psse_pack.py`, `emt_pack.py`, new `services/study_chain/dynamic_cases.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
