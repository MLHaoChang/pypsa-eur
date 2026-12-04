<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 52 Measured-trace input for the high-resolution load

Status: done
Model: claude-sonnet-5-5
Model tier: sonnet
Review: GK B
Blocked by: 06
Size: S
Wave: W2
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Let issue 06 take an uploaded measured load trace in place of, or to calibrate, the synthetic series. `adequacy/spectrum.py` already parses traces. The measured series is stored with provenance and the sampling interval, and the synthetic generator's step size and oscillation settings can be fitted to it.

## Acceptance

- A trace upload replaces the synthetic series in the template run (test)
- Calibration moves the synthetic spectrum toward the trace's band energy
- A trace with bad sampling or gaps is refused with a reason
- Provenance shows "measured" in the ledger
- Issue 06 tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/study_chain/hires_load.py` (from 06), `services/adequacy/spectrum.py`

## Guided / Expert surfaces

- Guided: "Use my measured data" on the load card
- Expert: trace upload and fit parameters

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (44) plan verdict, 2026-12-03, verbatim:

> GK A (44) plan GO for DC chain 52 (measured trace for the hi-res load), with conditions C1–C9. Record them verbatim under ## Comments in issue 52 before you ask for review (standing ruling).
> C1. measured=None is byte-identical to master's 06: windows, manifest and inputs_digest are pinned against literals or a stored master output, never the same code with an input monkeypatched to None (GK A (32)). The trace's sha256 enters inputs_digest only when a trace is present. Name and note never enter it.
> C2. Envelope: a measured window is never clipped, and that exemption from 06's "never exceeds the top" holds for the measured path only, by name. When the trace exceeds IT×(full+amplitude), the manifest's `it_bounds` carries the measured maximum as the top, and the window note says so, so any downstream check uses the real top. Test both an exceeding and a non-exceeding trace.
> C3. Resampling: upsampling is linear. Downsampling (trace dt < resolution_s) is a block mean, so energy is kept, and the window note records the trace's own max |ΔP| per step that the resample hides. Never decimate by point-picking. Test both directions against hand literals.
> C4. Tiling to the hour does not invent a step. The seam jump is ≤ the trace's own max |ΔP| per step (a short cross-fade or mirrored tiling, your choice), with a test that the tiled series' max step equals the trace's at the seam. The scaling to the hour mean is stated in the notes as a multiplicative scaling of the trace's shape.
> C5. Calibration (fit_to_trace): the fitted band is 0.1 Hz to min(20 Hz, fs/2), stated in the result. When fs/2 < 1 Hz, refuse with the reason ("sampling too coarse to calibrate oscillation") rather than fit noise. Test: a synthetic trace made from known parameters gives them back within a stated literal tolerance (not only "error after < before"). It returns a diff and never mutates the spec, as you planned; test that too.
> C6. Store and refusals: dt outside 20 ms–1 s, shorter than 10 s, flat (state the flatness threshold as a literal), NaN/inf and unknown unit are each refused by name, with a test per case. load_measured gives absent → None and tampered or malformed → "unreadable" with a reason (MARKER-UNREADABLE-1). Re-uploading the same bytes writes nothing (mtime unchanged, test). Writes are atomic, and the .npz and .json are committed together: the json is written last and carries the npz sha, so a crash between the two reads as unreadable, never as a mismatched pair (GK A2 (7)).
> C7. A polled read never takes the mutation lock or hashes the trace before it knows a trace is present (GK A (42) ruling 3). store_measured is called only from a writer that holds the project write lock; leave a docstring note for the 06b route.
> C8. Confidentiality: the test fixtures are synthetic traces only. No uploaded or client data enters the repo, logs or ledger text beyond the user's own name and note, stored in the project.
> C9. Before the OK: mp-code-review against issue 52, and scripts/coord/mutants.py on dc_hires_measured.py and the dc_hires_load.py hook, with survivors argued. Required kills: the sha in the digest, the no-clip path, block mean vs linear on downsample, the fs/2 band cap, the seam step, and the unreadable-vs-None split.

GK B (82) routed the plan to GK A. Rulings on the store path: malformed or tampered is unreadable, not absent (MARKER-UNREADABLE-1); an unchanged re-upload is no change.
