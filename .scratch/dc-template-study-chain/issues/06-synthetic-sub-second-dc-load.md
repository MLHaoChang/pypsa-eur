<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06 Synthetic sub-second DC load

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: ../../dc-template-review-2026-11-24/issues/05c-peak-uplift-assumes-training-shape.md
Size: L
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D3
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

A seeded generator of the IT + cooling + auxiliary load for event windows, at a resolution chosen per owner decision DC-CHAIN-D3:

- training load: step-synchronous GPU swings, checkpoint drops, job start and stop ramps;
- inference load: bursty arrivals;
- general compute load: flat with noise;
- cooling: a first-order thermal lag on IT heat, or the DC 13 plant when it is present;
- auxiliary load: a constant share.

The windows are energy-consistent with the hourly `hourly_profile`.

## Acceptance

- The hourly mean of the synthetic series equals the hourly profile within 0.5 %
- The spectrum peaks at the set step period
- The same seed gives the same series
- The envelope matches `dynamic_envelope` limits (test)
- The windows are stored as artefacts, not in the network

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

New `services/dc_hires_load.py`, `services/dc_workload_shapes.py`, `services/dc_load_profile.py`

## Surfaces

- Guided: None (feeds 09)
- Expert: Resolution, seed and window settings

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
