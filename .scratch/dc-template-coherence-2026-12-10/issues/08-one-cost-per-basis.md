<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One cost figure per stated basis; canvas results overlay

Status: done
Type: enhancement
Model: Sonnet. Review: UX.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 7.

## Problem

On the staged template one design's cost shows as four figures: Guided "Cost over the plan …", Results Summary (about 1 % above the Guided figure), Capacity expansion "Total system cost …" and "System cost build-up … per year" (about half again as large), and the status bar "LP objective … (discounted to the first period)". The single-year template shows the same figure as "… in this solve" (a one-week window) and as "… per year". Emissions in Mt CO₂ give no basis (year or plan). An "Allowed range" in Results while Capacity bounds MIN/MAX are blank. UPS battery reads MW in §5 and MWh on the canvas. The Expert canvas says "Results · Run a simulation to enable" and shows `genset_new 0 MW` after two solves.

## Acceptance criteria

- [ ] Every cost figure states its basis (window, per year, over the plan; discounted or not) in the same words, and two figures with the same basis agree.
- [ ] Emissions state per year or over the plan.
- [ ] Capacity bounds show the allowed range that Results reports.
- [ ] Storage shows power and energy with both units wherever one is shown.
- [ ] The canvas results overlay turns on after a solve.
- [ ] Shots of Summary, Capacity expansion and the Guided tile, both templates.

## Likely files

`frontend/src/pages/results/SummaryTab.tsx`, `frontend/src/pages/results/CapacityExpansion*.tsx`, `frontend/src/pages/hubDesign/cards/ResultsCard.tsx`, `backend/services/results/headline_kpis.py`, the canvas results overlay.

## Comments

- Status sweep 2026-12-12: Partial: cost basis stated and system cost tied to the LP objective (#2135, #2044). Left: canvas results overlay and remaining basis items.

- 2026-12-15 (PR 1): build-up and Summary emissions state the total-cost basis; canvas overlay polls the status. Left (second PR): storage MW and MWh together on the canvas, Allowed range vs blank capacity bounds, shots.

- 2026-12-15 (PR 2): canvas asset node and 3D label state MWh and MW together (no figure when the hours rating is unknown); Capacity bounds MAX placeholder reads "no limit" like Allowed range; shots in `shots/08-pr2/` (Summary both modes, Capacity expansion in Expert = resultTabs `capex`, canvas Results after a queued solve, both templates).
