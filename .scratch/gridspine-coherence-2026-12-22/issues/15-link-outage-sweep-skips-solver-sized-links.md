<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 The link-outage sweep skips links the solver sized

Status: ready-for-agent
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED on the scan, re-run by the review: `repro/C/s5_classb.py`
Related: Not ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/08, which is the workbook sheet

## What

The scan reads `p_nom`, not the solved size. With the grid import and site transformer sized from 0 (49.7 and 80 MW built), both drop out of the sweep and out of its refused list. From the code, the study then says no link carries outage data.

## Fix and acceptance

Read the capacity through `copt.solved_capacity`, with the activity mask.

- [ ] Sized links are swept; an inactive one is not
- [ ] A link left out is always named with its reason

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/adequacy/sweep.py:601`
