<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01m Series capacitors in the DC sensitivities artifact and the year ranking

Status: needs-triage
Review: GK A
Blocked by: none
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

GC-01f slice 2c lets `lodf.dc_base` and the DC connection capacity take a net with series
capacitors: a capacitor's N-1 is its bypass, and its rating is NaN. The artifact `ranking/` reads
(`lodf.to_sensitivities` → `schema/dc.DCSensitivities`) still refuses such a net by name, because:

- `validate_dc_sensitivities` requires the LODF diagonal to be -1 on every live column, but a
  bypass column's diagonal is `1/D[k,k] - 1` (its row is the corridor's flow);
- `ranking/severity.py` divides by `rating_mva`, so a NaN capacitor rating would make the
  severity NaN.

## What to build

- A `bypass` mask on `DCSensitivities` (validated: finite diagonal on bypass columns, -1 elsewhere;
  round-trips through the saved artifact).
- `ranking/severity.py` skips NaN-rated rows and flags the hour as partly evaluated, naming the
  capacitors (review-gk-a: a reader that filters on NaN flags what it skipped).
- Lift the `to_sensitivities` refusal; test the year severity on a capacitor net against a
  hand-computed DC N-1 at 1e-9.
- The N-2 screen (`contingency._n2_prepare`) refuses a capacitor net by name too: its DC prune
  divides by the NaN capacitor rating, and NaN never passes the threshold, so every pair would
  be pruned. Make the prune skip NaN-rated rows with a not-evaluated flag, then send capacitor
  pairs to the AC check (2b's bypass solve).
