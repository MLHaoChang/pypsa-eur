<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One cost figure per stated basis; canvas results overlay

Status: needs-triage
Type: enhancement
Model: Sonnet. Review: UX.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 7.

## Problem

On the staged template one design's cost shows as four figures: Guided "Cost over the plan … €380 m", Results Summary "€383.84 M", Capacity expansion "Total system cost €578 M" and "System cost build-up €577.78 M per year", status bar "LP objective € 380 m (discounted to 2027)". The single-year template mixes "€44.4 M in this solve" (a one-week window) with "€44.40 M per year". Emissions "1.32 Mt CO₂" give no basis. An "Allowed range" in Results while Capacity bounds MIN/MAX are blank. UPS battery reads MW in §5 and MWh on the canvas. The Expert canvas says "Results · Run a simulation to enable" and shows `genset_new 0 MW` after two solves.

## Acceptance criteria

- [ ] Every cost figure states its basis (window, per year, over the plan; discounted or not) in the same words, and two figures with the same basis agree.
- [ ] Emissions state per year or over the plan.
- [ ] Capacity bounds show the allowed range that Results reports.
- [ ] Storage shows power and energy with both units wherever one is shown.
- [ ] The canvas results overlay turns on after a solve.
- [ ] Shots of Summary, Capacity expansion and the Guided tile, both templates.

## Likely files

`frontend/src/pages/results/SummaryTab.tsx`, `frontend/src/pages/results/CapacityExpansion*.tsx`, `frontend/src/pages/hubDesign/cards/ResultsCard.tsx`, `backend/services/results/headline_kpis.py`, the canvas results overlay.