<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Guided dead ends: the front, the study-basis link, assistant buttons

Status: ready-for-agent
Blocked by: 02
Type: enhancement
Model: Sonnet. Review: UX.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` stalls S14, S17.

## Problem

Guided §10 offers "Cost, reliability and CO₂ front: Not run yet … Run the study in Expert ›" and "Business case: not set › Open in Expert". Guided §8 "See the full study basis ›" switches the app to Expert Solver settings; the walk did not confirm a Back pill. The owner's core asks (the front; the business case) therefore need a mode switch. "Fix with the assistant" and "Let the assistant do this" are shown when no API key is set, so they are dead ends.

## Acceptance criteria (owner decision DC-COH-D5 (a), 2026-12-10; the business case is 11b)

- [ ] The front can be started from its Guided tile with the Goal's defaults; the result shows in the tile with "Show the engineering detail ›".
- [ ] The Guided study's front stage (`services/adequacy/eh_study.py:894`, `_stage_front`) solves against the project's sidecars as the Expert front does since C#02 (`front_runner._snapshot_sidecars`, `run_front_study(..., storage_dir=)`); today it runs with no project directory, so an island project gets the plain refusal line, not solved points (GK A on #2554).
- [ ] When the front reaches Guided, its island refusal lines (C#02, `services/adequacy/front.py` `_ISLAND_LINES`) name the place by mode: Guided points to the "Island requirements" card in section 8, Expert to the Island block of Grid study (UX (44) on C#02).
- [ ] Every remaining cross-mode link sets the Back pill with the origin card's title (UX rule #1757).
- [ ] Assistant buttons are hidden or say "Set up the assistant" when no key is set.
- [ ] Shots in Guided and Expert.

## Likely files

`frontend/src/pages/hubDesign/cards/ResultsCard.tsx`, `frontend/src/pages/hubDesign/cards/GoalCard.tsx`, `frontend/src/pages/results/openPanel.ts`, `project_templates/business_case_presets/eh_datacenter.json`.

## Comments

- Status sweep 2026-12-12: Partial: assistant setup card and no-key handling landed. Left: Guided front tile and study-basis link.
- GK A (54) plan verdict 2026-12-14 (GK A (43)): the sidecars criterion landed in te 59 (45bbdeb0); an extra test must run the real `run_front_study` on an island project. NO-GO on a `/results/front` route that builds the Goal's levels from a bare pack (it would not compute what the Guided front stage computes: no pack applied, no Goal overrides, different point count, applicable records, Goal outside the fingerprint). Revised plan: the tile starts the Guided study with the `front` stage. GO on mode-worded island refusal lines (`text` byte-identical, `text_guided` beside it, frontend falls back to `text`).
- UX (49) placement GO 2026-12-14: tile runs in place (blocked reason as visible text, running line beside Stop, out-of-date line and "Run the front again", shared unavailable sentence on failure); "Show the engineering detail ›" through withReturnFrom; Back pill "Back to What this study must meet".
