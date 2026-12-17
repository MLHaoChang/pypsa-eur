<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 46 DC-load power-quality emissions and check

Status: done (#2377, #2812); per-unit spectra and the check record follow in 46c (46c-power-quality-spectra-and-stage-record.md)
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 40, 06
Size: M
Wave: W2
Source: DC study-chain gap assessment (owner, 2026-12-03); owner decision DC-CHAIN-ADD-1
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Emission inputs for the DC load: harmonic current spectra (rectifier and power-supply stages, UPS, cooling drives) and flicker or voltage-fluctuation from fast load steps. They are checked at the point of connection against the limits in the study-basis record (issue 40), using the existing harmonic, flicker and TDD screens. Filter design stays out of scope.

## Acceptance

- Template emission set gives a pass or fail per limit (test)
- A step from issue 06 gives a Pst value that matches the flicker screen's own result
- A limit tightened in the record flips the verdict
- Defaults carry a source; unsupplied spectra are listed as data gaps
- Existing static-screen tests stay green

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`gridspine/static/harmonics.py`, `flicker.py`, `current_tdd.py`, `services/adequacy/flicker_inputs.py`, new `services/study_chain/pq_check.py`

## Guided / Expert surfaces

- Guided: "Power quality at the connection" card, pass or fail with the worst limit
- Expert: emission table, limits, margins

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).

## Comments

GK A (45) plan verdict, 2026-12-04, verbatim:

> GK A (45) → DC 46: plan GO under conditions P1–P10. Record them verbatim under ## Comments in the issue file before the PR goes up.
>
> Q1: keep Plt and the per-order limits from the profile, labelled "grid-code profile, not in the study basis" (P6). Q2: yes, file 46b (route + UI, UX 40) after #2361 merges, and name it in the body.
>
> P1 Equivalence is proved, not assumed. pst(d_ref, r_eq) must equal (Σ t_f,i / T_p)^(1/3.2) to tolerance across the screen's whole r range, low rates included. If flicker.pst(d,r) is a curve fit rather than the analytic form, test where they diverge and use the analytic sum for the verdict. The analytic method's F = 1 (step shape) is conservative for ramps; disclose it.
> P2 Windows: Pst is judged per 10-min interval (T_p = 600 s), taking the worst interval of the worst HiresWindow. Plt is the cubic mean of 12 consecutive Pst. Refuse or flag a window shorter than 600 s, and never scale it up silently.
> P3 Never a silent pass. Any criterion that is unknown (outside the method, missing S_k or vn_kv, no spectrum and no topology) makes the overall verdict "incomplete", never "pass". The worst limit is chosen among the judged rows only. A test: everything else passes and flicker is unknown, and the verdict is not pass.
> P4 Assumed inputs: pf 0.95, the demo spectra, the DEFAULT_XR fallback and the 0.05 % S_k hysteresis each carry a source string and a data-gap row. A verdict that rests on any demo spectrum is marked "indicative (demo spectra)".
> P5 Harmonic summation goes through harmonic_table's existing method (state which, e.g. the IEC 61000-3-6 summation exponents). Don't sum arithmetically in pq_check unless that is what the screen does, and then say so. TDD's I_L comes from the stated max demand, with its source.
> P6 criterion_fingerprint covers every limit used, the profile-sourced ones included (per-order U_h, Plt, TDD standard) plus the PoC inputs, so a profile change marks the check stale. Over-reporting staleness is fine; under-reporting is not.
> P7 Pure and read-only: no writes, and no ctx.network (the route in 46b goes through ctx_read). Don't edit basis.py (GK B's) or the existing screens' numbers. The existing screen tests stay untouched.
> P8 voltage_changes: hysteresis on turning points, a monotone ramp counts as one change, and sub-band noise is dropped. Test a ramp with a reversal inside the band, and a series exactly at the band edge. equivalent_rate refuses window_s ≤ 0 and an empty step list (no change gives Pst 0 explicitly).
> P9 Basis: cite only public standards (IEC 61000-3-3/-3-6/-3-7, IEEE 519) and SAGC (May 2026). No client names or figures.
> P10 TDD tests as listed, plus mutants.py on both modules: the exponent 3.2, the 60/window factor, the hysteresis comparison, the unknown→incomplete path and the worst-limit selection. Survivors are killed or argued in the body. Send me the PR number and head SHA.

- Status sweep 2026-12-12: Partial: pq_check module and tests landed (#2377). Left: route, Guided card and Expert table (split to 46b).
