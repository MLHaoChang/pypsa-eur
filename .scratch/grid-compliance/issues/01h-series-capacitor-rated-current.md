<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01h Series-capacitor rated-current check

Status: needs-triage
Review: GK A
Blocked by: GC-01f
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A, gridspine)

## Why

GC-01f puts series capacitors in the AC contingency, capacity and planning screens, but none of them
judges a capacitor's loading: the campus input carries no series-capacitor current rating, so its
loading is NaN and the N-1 LEDGER says so (GK A2 condition L3 on GC-01f slice 2b).

## What to build

- A rated current per bank in the campus input (IEC 60143-1 rated current of the capacitor unit
  string), validated.
- The screens judge a capacitor's current against it, in intact and N-1 states, like a line.
- Lift the LEDGER line once it is judged.
