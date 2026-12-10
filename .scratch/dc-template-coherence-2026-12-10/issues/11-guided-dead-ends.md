<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Guided dead ends: front, business case, study basis

Status: needs-triage
Type: enhancement
Model: Sonnet. Review: UX.
Size: M
Blocked by: owner decision D5 in `../README.md`.
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` stalls S14, S17.

## Problem

Guided §10 offers "Cost, reliability and CO₂ front: Not run yet … Run the study in Expert ›" and "Business case: not set › Open in Expert". Guided §8 "See the full study basis ›" switches the app to Expert Solver settings; the walk did not confirm a Back pill. The owner's core asks (the front; the business case) therefore need a mode switch. "Fix with the assistant" and "Let the assistant do this" are shown when no API key is set, so they are dead ends.

## Acceptance criteria (shape per D5 (a))

- [ ] The front can be started from its Guided tile with the Goal's defaults; the result shows in the tile with "Show the engineering detail ›".
- [ ] §7 offers a revenue model choice from the business-case presets; §10 shows the business-case headline.
- [ ] Every remaining cross-mode link sets the Back pill with the origin card's title (UX rule #1757).
- [ ] Assistant buttons are hidden or say "Set up the assistant" when no key is set.
- [ ] Shots in Guided and Expert.

## Likely files

`frontend/src/pages/hubDesign/cards/ResultsCard.tsx`, `frontend/src/pages/hubDesign/cards/GoalCard.tsx`, `frontend/src/pages/results/openPanel.ts`, `project_templates/business_case_presets/eh_datacenter.json`.