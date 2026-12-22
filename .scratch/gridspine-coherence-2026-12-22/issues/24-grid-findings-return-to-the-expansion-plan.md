<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 Grid findings return to the expansion plan

Status: needs-triage
Size: L
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: READ-ONLY: connection capacity, N-1, inertia and strength results are read by the panel, workbook and chat only
Related: 23
Blocked by: ../../dc-template-study-chain/issues/32, ../../dc-template-study-chain/issues/29

## What

Outside the data-centre chain, nothing a grid study finds returns to the expansion plan.

## Fix and acceptance

Owner decision GRID-FEEDBACK-1: yes, after DC 32 and DC 29, reusing their constraint format for line limits, connection capacity and inertia. Needs a slice plan and GK A's GO before building.

- [ ] A failed grid check produces a named constraint with its source, and a re-plan that respects it
- [ ] A finding with no matching constraint is listed as unresolved
- [ ] An out-of-date grid study produces no constraint

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/study_chain/feedback.py`, `services/adequacy/sizing_loop.py`, `services/gridspine_service.py`

## Comments

**2026-12-22 · Owner answer, relayed by the coordinator.** GRID-FEEDBACK-1, as above.
