<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-11 Benchmark: IEC 61400-27-2 pre-filter and transient / quasi-steady sub-windows

Status: done (2026-12-18): merged in #2782. Follow-up still open: G2 (check the assumed 15 Hz cut-off and 0.14 / 0.5 s durations against IEC 61400-27-1 Annex C and 27-2).
Type: task
Parent: `.scratch/grid-compliance/spec.md` (follow-up of GC-07, GK A2 condition B1)
Gated: yes (GK A, gridspine)

`gridspine/readback/benchmark.py` computes whole-window ME, MAE and MXE after linear resampling.
IEC 61400-27-2 also low-pass filters both signals before comparison and splits each window into
a transient part and a quasi-steady-state part, judging them separately. Until this lands, every
benchmark row carries `method = "whole-window metrics; no IEC pre-filter or sub-window split"`.

## What to build

1. An optional low-pass pre-filter (the standard's filter order and cut-off), applied to both
   frames on the common grid before the errors are computed.
2. A split of each window into transient and quasi-steady-state sub-windows at stated durations
   after each event, with tolerances keyed per sub-window.
3. `METHOD` per row reflects what was applied.

## Done when

- A step filtered by the pre-filter matches a hand-computed response within one sample.
- Sub-window boundaries match the stated durations; a row says which sub-window it is.

## Comments

**2026-11-17 triage (SCALE-1; GK A2 4 priority view).** Parked: useful but it blocks nothing (GK A2 4). Set ready-for-agent when a verdict needs it.

**2026-12-08** Re-triage (coordinator): parked by priority, not blocked; filter order and cut-off come from the standard's spec.

**2026-12-16 GK A (55) plan GO with conditions.** G1 with neither option the output is byte-identical to before (no `subwindow` key, METHOD and bounds unchanged; pinned by a whole-result literal). G2 the 15 Hz cut-off and the 0.14 / 0.5 s durations are assumed, not checked against the standard's text: constants and METHOD say so, never "IEC" as a pass claim. G3 the filter steps each grid interval at its actual length (the last one can be shorter than dt). G4 filter tests: steady start on a non-zero constant, identical frames give zero error at any fc, mutants (one side only, forward Euler) killed; Nyquist and each bad fc refused separately. G5 `transient_s` refusals each separate: not a mapping/non-finite/≤0, unknown window, first window, duration at or past the window end. G6 one tolerance test per tier plus all-four, precedence mutants killed; unsplit or unknown sub-window keys refused. G7 no callers outside tests; mutants on benchmark.py listed.

**Open item (G2).** Check the pre-filter cut-off (assumed 15 Hz) and the transient durations (assumed 0.14 s after fault start, 0.5 s after clearance) against the IEC 61400-27-1 Annex C and IEC 61400-27-2 text; only the filter type (2nd-order critically damped) is confirmed.
