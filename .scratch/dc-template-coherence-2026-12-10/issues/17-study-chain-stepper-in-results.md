<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Study chain: a stage stepper at the head of §10 Results

Status: in-progress (PR #2733; real-chain shots in 17b)
Blocked by: 01
Type: enhancement
Model: Sonnet. Review: UX + GK B.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 5; owner decision DC-COH-D4 (a), 2026-12-10.

## Problem

The study chain has no view: stage records exist only in the API (`GET /study-chain`), and the only hint is the scenario-bundle text. SC#36 (Guided stage cards and stepper) and SC#37 (Expert workspace) planned separate surfaces. The owner chose one stepper at the head of §10 Results that reads the §1–§9 inputs, with the study basis staying in §8.

## Acceptance criteria

- [x] On a project with a study chain, Guided and Expert §10 open with one stepper of the eight stages, in the record's order, each with its state in ResultState words (not run yet, done, out of date) and the reason a stage is out of date.
- [x] Each done stage links to its result in the existing Results tab (`showResultsTab` with request-then-scroll); a stage with no view yet says so in plain words, with no link (UX (af)).
- [x] The stepper shows "Study basis: Set in Scenarios & optimisation ›" and no basis editor.
- [x] Stage names come from one word map shared with the harness workflow `dc-study-chain` (see 10).
- [x] A project without a chain shows no stepper.
- [ ] Shots on the staged template after a chain run (01), Guided and Expert, light and dark. PR #2733 carries shots of the stepper on a mocked chain response (`shots-17/`); the real-chain shots are [17b](17b-stepper-real-chain-shots.md).

## Likely files

`frontend/src/pages/Results.tsx`, `frontend/src/pages/hubDesign/cards/ResultsCard.tsx`, `frontend/src/api/` (study-chain client), `backend/services/study_chain/record.py`.

## Coordinate with

SC#36 and SC#37 (`../../dc-template-study-chain/issues/`): this issue is their placement under DC-COH-D4. The coordinator updates their files; this PR does not edit them.
