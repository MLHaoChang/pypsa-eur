<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The Guided study solve is not seen by the grid checks or the investment case

Status: ready-for-agent
Type: bug
Model: Opus. Review: GK B.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 6, stall S18.

## Problem

After Guided §9 "Run study" finishes, §10 shows "Hour-by-hour operation: Solved", but:
- "Run grid checks" says "The grid checks come from the hour-by-hour solve of the whole network, which has not run yet", and `POST /api/campus-electrical/{p}/draft` answers 422 (cause not traced);
- "Run the investment case" answers `POST /api/results/investment_case` 409 `not_solved` ("needs: A solved project — Run the solve").

A separate "Run the solve" makes both work. After that the investment case says "Out of date: the campus study changed since this report was computed" with nothing edited, and "Tax: not established" while the tax pack is set. The workflow design has one Run (W4).

## Acceptance criteria

- [ ] On a fresh project from either template, one "Run study" makes the grid checks and the investment case runnable without a second solve, or the one Run runs them.
- [ ] The 422 on the campus draft is traced; its cause reaches the UI as a sentence with the fix.
- [ ] The investment case is not "Out of date" when no input changed since the run it read.
- [ ] "Tax: not established" names the missing tax input, or the set tax pack is used.
- [ ] Test: study solve → grid checks and investment case available, both templates.

## Likely files

`services/solver_service.py`, `services/run_profiles.py`, `routers/results.py` (investment case), `services/campus_electrical_service.py`, `frontend/src/pages/hubDesign/cards/ResultsCard.tsx`.