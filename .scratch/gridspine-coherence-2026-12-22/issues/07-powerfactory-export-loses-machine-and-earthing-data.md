<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 The PowerFactory export drops machine and earthing data without saying so

Status: ready-for-agent
Size: M
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/D/t9_vector.py`
Related: Machine part is ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/35; earthing and clock are new. One PR for both

## What

Gensets are written as `ElmGenstat` with no subtransient reactance or inertia. A clock-1 transformer gets vector-group number 0, and no winding earthing or zero sequence is written. `not_written` and `notes` are both empty.

## Fix and acceptance

First slice: list each omission in `not_written`. Second slice: `ElmSym` with its type data, and the clock number.

- [ ] The omissions are listed for every pack that has them
- [ ] Attribute names not verified in the tool are marked so (GC-15)

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/handoff/dgs_writer.py:526, 598-625`
