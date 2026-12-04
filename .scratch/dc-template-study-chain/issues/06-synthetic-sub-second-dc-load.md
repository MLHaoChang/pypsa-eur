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

GK A (43) plan verdict, 2026-12-03, verbatim:

> GK A (43), plan verdict for DC chain 06 (synthetic sub-second DC load): GO, one PR, with these conditions. Record them under ## Comments in the issue file.
> C1 (the hour mean, without breaking the bounds). The additive offset that makes the hour mean exact can push IT above it_mw or below idle after clipping. After the offset, assert idle·it_mw ≤ IT ≤ it_mw. Where the offset would break that, use a documented fallback (scale the deviation about the mean, or clip and record the residual in the manifest), never a silent clip that moves the mean. Test the IT hour mean at 1e-9 relative, not 0.5 %. Facility may keep a stated tolerance, if the PR names why.
> C2 (the slew limit is real). Add a test where the raw shape exceeds max_dp_dt and the output is limited, and mutate the limiter off: the envelope test must kill it. When dynamic_envelope gives no max_dp_dt for the kind, refuse by name; never treat it as unlimited.
> C3 (kinds are explicit, per GK A ruling #2299 C2). Dispatch training / inference / flat / mixed explicitly. Any other kind refuses, or takes the most severe shape (training) with a note; never flat or zero. Test an unknown kind.
> C4 (validation). Every float in HiresLoadSettings is Finite with explicit bounds: resolution_s 0.02–1.0; window_s in (0, 3600]; n_windows ≥ 1 with a cap; τ > 0; aux_share in [0, 1]; and the burst rate, size, duration and noise share ≥ 0. Handle a window_s/resolution_s that isn't an integer explicitly (refuse or round, stated and tested). A seed is required and recorded, so the result is reproducible.
> C5 (no hidden coupling to results). hourly_profile stays byte-identical: add a pin test against master's output for all four kinds. hourly_parts sums to it exactly. No network write; test that the file is untouched.
> C6 (artefacts are honest about staleness). manifest.json records the spec, the seed, the source hourly year's digest (or the network fingerprint) and the event hours chosen. A reader that finds the inputs changed reads stale, never current. Event-hour picking is deterministic on ties (state the rule, with a test). Writes go through atomic_io under the project directory only.
> C7 (the cooling seam). The FirstOrderLag default is tested on a step input: 63 % at τ, and the hour mean matches. The CoolingModel seam is a typed callable with no plant logic.
> C8 (mutants). Run scripts/coord/mutants.py on dc_hires_load.py and the new shapes, and list the survivors in the PR body. The offset, the slew limiter, the τ lag and the event-hour selection must each be killed.
> The skipped follow-ups (route/UI, bundle carry, stage-record wiring) are accepted; file them. Public SAGC and generic engineering only (SAGC-1). Send me the PR when it's up.

GK A (43) on C1's upper bound, 2026-12-03, verbatim:

> GK A (43) on DC chain 06 #2322, C1's upper bound: accepted. The bound is the envelope's own top, IT MW × (full_share + oscillation_amplitude_share), not nameplate. The synthetic series has to stay inside the envelope dynamic_envelope states, and one source of truth beats two. Conditions: (a) name the bound and its source in the docstring and the manifest; (b) a test that the series peak reaches the envelope top in a training window and never exceeds it; (c) if anything downstream compares this series with a nameplate or connection limit, it uses the same envelope top. Ask for the OK with the C8 survivors in the body, and I'll review then.

GK A (44) inherited the GO (Ruling 1: conditions verbatim here before review).

Skipped follow-ups, accepted and filed: 06b (Expert settings route), 06c (bundle carry of `dc_hires/`), 06d (stage-record wiring).
