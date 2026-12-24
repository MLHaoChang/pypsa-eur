<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 The planning study accepts a real project's grid

Status: needs-triage
Size: L
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: READ-ONLY: the driver always loads the built-in 39-bus grid, and a project whose generators differ is refused by name
Related: 10, 20
Blocked by: 10

## What

The planning-to-dynamics study runs only on the built-in 39-bus grid, so a real expansion project cannot enter it.

## Fix and acceptance

Owner decision REAL-GRID-DYN-1: yes, in slices. The first slice takes projects whose lines and transformers have full data; the rest are refused by name. Needs a slice plan and GK A's GO before building.

- [ ] A project with full data runs load flow, N-1 and short circuit on its own grid and solved sizes
- [ ] A project with missing data is refused, naming the elements and the missing fields; nothing is defaulted silently
- [ ] The 39-bus study is unchanged

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`gridspine/drivers/year_study.py`, `gridspine/producers/pypsa_nodal.py`, `services/gridspine_service.py`

## Comments

**2026-12-22 · Owner answer, relayed by the coordinator.** REAL-GRID-DYN-1, as above.
