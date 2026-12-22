<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19 The stated rated power factor does not set the campus MVA

Status: ready-for-agent
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/B/test_b2.py::test_pf`
Related: Same file as 12; do together with 03 or after

## What

The draft divides by a fixed 0.8 or 0.95; the island plan uses the stated value. At 0.95 a 10 MW genset is 12.5 MVA in one and 10.5 in the other.

## Fix and acceptance

Use the stated value in the draft; the fixed ones stay the assumed default.

- [ ] Both engines give the same MVA; templates that state none are unchanged

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/producers/campus.py:471, 860-862`
