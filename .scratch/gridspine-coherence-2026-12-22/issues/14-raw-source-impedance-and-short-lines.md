<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 14 The PSS/E file has fixed source impedances and rounds short lines badly

Status: ready-for-agent; partly done (#3128), checked 2026-12-30; left: Very short lines are still rounded badly in the PSS/E file, and the grid and converter source impedance is still a fixed 0.15.
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, t4 re-run by the review: `repro/D/t9_vector.py`, `t4_small.py`
Related: Grid part is ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/34. Start after #3038 and #3039 merge; the queued open-switch fix is in the same file

## What

Every machine and the grid get ZX 0.15: the grid reads as 667 MVA against 250. Branch R and X carry five decimals: a 10 m line at 132 kV is 58 % off, 50 to 100 m is 5 %, and at 220 kV 10 m becomes a zero-impedance jumper. The SEQ file of the same pack has the right grid value.

## Fix and acceptance

Write ZX from the grid fault level and each unit's subtransient reactance, and ten decimals as series capacitors have. Without data, keep 0.15 and list it as assumed.

- [ ] RAW, SEQ and DYR agree per machine
- [ ] Round-trip error below 0.1 % for every line in the sweep

DC study chain issue 83 does the genset part: a genset's ZX is the X''d of its .dyr record. The grid's ZX and the
converters' stay open here, and so does the branch precision.

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/handoff/raw_writer.py:505, 558, 581`
