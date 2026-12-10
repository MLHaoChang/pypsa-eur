<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 The investment case needs a dispatch-solve path from the hub

Status: needs-triage
Blocked by: none
Owner decisions: DC-COH-D5 (the business case starts from Guided §7); review finding C#02.
Source: template-e2e 31 (CI browser checks for uncovered journeys), found 2026-12-10.

## Problem

On the data-centre hub, Results > Commercial & finance > Investment case says "The investment case needs: a solved project — Run the solve". The link calls `requestRunSolve`, and on a hub template the header Run starts the reliability study, not the dispatch solve. The study finishes ("Reliability study finished") and the card still says "needs a solved project". The business case then stays blocked ("needs a current investment case: run it first").

Found by a browser journey: after the hub study ran twice, "Run the solve" was clicked and the card was still blocked after 15 minutes. No other control in the hub journey runs the dispatch solve.

## Acceptance criteria

- [ ] From the data-centre hub a user can reach a finished investment case and a business case with a project NPV without leaving the app's own controls (a dispatch-solve path, or the card runs what it needs).
- [ ] The card's "Run the solve" link starts the run the card is waiting for.
- [ ] `template-journeys.mjs --mode full` gains the CI step dropped from template-e2e 31: Investment case built from the preset, NPV shown (`bc-kpi-project_npv`), with a deliberate break shown failing.

## Likely files

`pypsa-gui/frontend/src/pages/results/investment/InvestmentCaseRunPanel.tsx`, `pypsa-gui/frontend/src/layout/AppHeader.tsx` (`runSolveRequest`), `pypsa-gui/frontend/scripts/template-journeys.mjs`.
