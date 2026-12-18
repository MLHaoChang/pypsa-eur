<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# GC-01o A boundary test for the post-outage resonance floor

Status: needs-triage
Review: GK A
Blocked by: none
Type: task
Parent: `.scratch/grid-compliance/spec.md`
Gated: **yes** (GK A2, gridspine)

## Why

`lodf._refuse_post_outage_resonance` floors its bound at `_ISLAND_TOL` (1e-8). Without the
floor, the rounding across a radial outage (1 - D[l,l] exactly 0) reads as resonance. The
tests kill dropping the floor, but a mutant raising it to 1e-4 survives: the floor acts only
below |1 - D[l,l]| of 1e-9. GK A2 asked for this on #2291 (2c).

## What to build

- Test: a net where the floor decides. One outage has |1 - D[l,l]| just under the floor's
  reach and a genuine post-outage resonance (|D[k,l] D[l,k]| well above 1e-8), so it is
  refused. A radial outage whose rounding cross term is below 1e-8 is taken as islanding.
- The test must kill floor values of 1e-4 and 1e-12.
