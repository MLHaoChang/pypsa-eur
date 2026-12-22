<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 The planning study ignores what the expansion built

Status: needs-triage
Size: S (refuse) / L (carry)
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/A/a2_study.py`
Related: none

## What

Reinforced branches are judged at the old rating, new or switched-off lines are ignored, and wind built to 2400 MW keeps a 600 MVA fault rating. Periods are flattened to hours 0 to 5 with no label. The manifest names the built-in grid, but no message names a difference.

## Fix and acceptance

Slice 1: compare with the built-in grid and list the differences; carry period and timestamp. Carrying them across depends on Q3.

- [ ] Every difference is listed in the manifest and the panel

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/producers/pypsa_nodal.py:542, 610-659`
