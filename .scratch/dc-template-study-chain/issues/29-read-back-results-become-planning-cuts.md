<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 29 Read-back results become planning cuts

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: ../../grid-compliance/issues/27-psse-pack-readback.md, ../../grid-compliance/issues/30-campus-emt-results-upload-ui.md, 28, 32, 49
Size: L
Wave: W6
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A mapping table from judged failures (frequency nadir, RoCoF, voltage recovery, ride-through trip, EMT instability, oscillation) to sizing-loop cut keys (GFM MVA floor, online inertia or headroom, POC ramp limit, filter on). It is applied through issue 32's loop, carries provenance, and lists unmapped failures as unresolved.

## Acceptance

- A hand-written failing result CSV produces the expected cut and a re-plan (test)
- A passing pack produces no cut
- An out-of-date pack (fingerprint mismatch) is refused with a reason

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/readback/judge.py`, `services/adequacy/sizing_loop.py` (`CUT_DIRECTIONS`), `services/study_chain/feedback.py`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
