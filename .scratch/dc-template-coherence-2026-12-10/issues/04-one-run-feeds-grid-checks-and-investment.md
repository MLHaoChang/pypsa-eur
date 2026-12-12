<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The Guided study solve is not seen by the grid checks or the investment case

Status: done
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

- [x] On a fresh project from either template, one "Run study" makes the grid checks and the investment case runnable without a second solve, or the one Run runs them.
- [x] The 422 on the campus draft is traced; its cause reaches the UI as a sentence with the fix.
- [x] The investment case is not "Out of date" when no input changed since the run it read.
- [x] "Tax: not established" names the missing tax input, or the set tax pack is used.
- [x] Test: study solve → grid checks and investment case available, both templates.

## Likely files

`services/solver_service.py`, `services/run_profiles.py`, `routers/results.py` (investment case), `services/campus_electrical_service.py`, `frontend/src/pages/hubDesign/cards/ResultsCard.tsx`.

## Resolution

Owner decision DC-STUDY-RUN-1 (2026-12-11): the investment case and the grid checks follow the study's run when the project has no solve of its own, as Results and the workbook do (TE2E-30-1). They choose their run through the one results selector (`routers/results.py` `_results_run`). The finished study saves its held solve beside the project (`study_solve.nc` + stamp), only while nothing was edited since it started; no copy, bundle, fork or snapshot carries it.
- 422 traced: gridspine `draft_from_project` refused the saved `network.nc` ("the project is not solved"), because the study's solve was held in memory only. The refusal now says the grid checks read the latest run and offers that run.
- "Out of date": reproduced only when the grid checks finish after the case. The campus equipment they buy is a real input of the case (IC G3). That part now reads "the grid checks' equipment changed" (`financeModel.ts`), and the new part, which run the case read, reads "the run it reads".
- Finance inputs: the case reads them live, also on the study's run. `PUT /finance` does not count as an edit since the study (no edit counter), so a finance change never makes the study's run unreadable; its own staleness part still marks the report out of date (`routers/results.py` `_ic_cfg`).
- Tax: the template's `eu_de` pack is used (section ok, both templates). When tax is not established, the note names each missing input in words (`finance/report.py` `tax_note`).
- Test: `pypsa-gui/backend/tests/test_dc_one_run_feeds_checks.py`.
