<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06 Synthetic sub-second DC load

Status: done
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

## Comments

GK A plan verdict (2026-12-03): GO, one PR, with these conditions.

- C1 The hour mean, without breaking the bounds: after holding the hour to its mean, IT stays inside the idle-to-peak range; where a shift would cross it, a documented fallback (scale the deviation about the mean), never a silent clip. IT hour mean tested at 1e-9 relative.
- C2 The slew limit is real: a test where the raw shape exceeds max_dp_dt and the output is limited; a missing max_dp_dt is refused by name.
- C3 Kinds are explicit (GK A ruling #2299 C2): training / inference / flat / mixed; an unknown kind refuses, tested.
- C4 Validation: every float Finite and bounded; a window_s or resolution_s that is not a whole number of samples refused, tested; the seed required and recorded.
- C5 No hidden coupling to results: hourly_profile pinned to master's output for all four kinds; hourly_parts sums to it exactly; no network write, tested.
- C6 Artefacts are honest about staleness: the manifest records the spec, the seed, the inputs' digest and the event hours; a reader with changed inputs reads stale; event-hour ties are deterministic (stated, tested); writes through atomic_io under the project directory.
- C7 The cooling seam: FirstOrderLag tested on a step (63 % at τ) and on the hour mean; CoolingModel a typed callable, no plant logic.
- C8 Mutants on dc_hires_load.py and the new shapes, survivors listed in the PR body.

Skipped follow-ups, accepted and filed: 06b (Expert settings route), 06c (bundle carry of `dc_hires/`), 06d (stage-record wiring).
