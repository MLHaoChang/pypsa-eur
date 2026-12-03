<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01l Exact lightsim2grid mapping for an off-nominal HV rating, or an off-nominal rating with a tap

Status: needs-triage
Review: GK A
Blocked by: none
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

GC-01j carries an untapped off-nominal LV rating into lightsim2grid 0.10.1 as an equal LV ratio
tap (exact). It refuses by name the two shapes it cannot carry exactly:

- a transformer rated off its HV bus's kV;
- a transformer rated off nominal that also has a tap.

`ingest/campus.build_campus` can build both (`campus.py:224`, `:691`, `:708`: a rating within
±10 % of the bus kV, with or without a tap block). No production caller sends a campus
transformer net to `contingency.gridmodel_for` today, so nothing is refused today. Once one is
sent, the refusal blocks it. Without the refusal, the error is up to 2.4e-3 pu |V| for an HV
rating off nominal, and up to 5.2e-2 pu |V| and 5.4 % loading for a tap plus an off-nominal LV
rating (probed against `runpp`).

## What to build

Owner question pending (GC-01j R6): keep the refusal, map exactly, or reject at ingest. If
mapping: fold the off-nominal ratios and the tap into one equivalent ratio (and impedance base)
on the lightsim copy. Test it against `runpp` at 1e-6 on the whole vm and loading arrays, for
each tap side, in the base case and under N-1.

## GK A2 (10) follow-ups from #2287 (non-blocking)

- An out-of-service transformer with an off-nominal rating is refused too (it could be skipped).
- A tap at its neutral position counts as "tapped", so an off-nominal rating with a neutral tap is refused.
- A NaN shunt `step` is not refused by name.
- No end-to-end campus-study test runs the lightsim copy yet.
