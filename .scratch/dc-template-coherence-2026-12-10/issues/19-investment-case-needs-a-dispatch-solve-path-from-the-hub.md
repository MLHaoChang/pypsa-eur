<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 The investment case needs a dispatch-solve path from the hub

Status: ready-for-agent
Blocked by: none (19b lands AC3's preset cost cells; owner decision COH19-SPLIT-1)
Owner decisions: DC-COH-D5 (the business case starts from Guided §7); review finding C#02.
Source: template-e2e 31 (CI browser checks for uncovered journeys), found 2026-12-10.

## Problem

On the data-centre hub, Results > Commercial & finance > Investment case says "The investment case needs: a solved project — Run the solve". The link calls `requestRunSolve`, and on a hub template the header Run starts the reliability study, not the dispatch solve. The study finishes ("Reliability study finished") and the card still says "needs a solved project". The business case then stays blocked ("needs a current investment case: run it first").

Found by a browser journey: after the hub study ran twice, "Run the solve" was clicked and the card was still blocked after 15 minutes. No other control in the hub journey runs the dispatch solve.

Two more findings from the same journey (2026-12-10), after the dispatch solve was run by hand from Results > Summary > "Run the solve":
- The same non-dispatch link sits on the Grid connection card ("Run the solve" under the campus file): on a hub it starts the study, so "Draft from project" stays blocked ("needs the hour-by-hour solve").
- With the solve done, the investment case runs and the preset's lines apply, but the business case needs the lines filled by hand (empty prices and quantities, "Fix the N refusals above to run") and every NPV/IRR tile reads "Not established: needs its linked output, which is kw per gpu missing". `kw_per_gpu` is a run parameter (`BusinessCaseConfig.kw_per_gpu`) with no field anywhere in the UI. Removing the GPU-hours line instead leaves the share lines with nothing to take a share of.

## Acceptance criteria

- [x] From the data-centre hub a user can reach a finished investment case and a business case with a project NPV without leaving the app's own controls (a dispatch-solve path, or the card runs what it needs). #2594 and #2634: the full-mode journey runs the investment case from Results > Commercial & finance and reaches `bc-kpi-project_npv`.
- [x] The "Run the solve" links on the Investment case card and the Grid connection card start the project's one run (`requestProjectRun`): the study in Guided on a hub, which the investment case and the grid checks now read (DC-STUDY-RUN-1, coherence 04); otherwise the dispatch solve, never the study again in Expert.
- [ ] The business case on the DC hub reaches a project NPV from the preset: the preset fills the quantities, the cost lines and kW per GPU, and kW per GPU has a field; the user types only the revenue prices, asked with their public-range hint (owner decision DCBC-REV-PRICE-1, keeping DCBC-SCOPE-1 Q4). The kW per GPU field shipped with coherence 04's PR. #2634: the GPU-cloud preset carries kW per GPU (assumed, public datasheet source) and fills it on both apply paths, with an Assumed/Stated pill; a stated value stays (P2). The preset still leaves the Facility and IT-hardware quantities and the IT-hardware, Staff and Network prices empty; those are 19b (COH19-SPLIT-1), and this issue stays open until 19b lands. 19b fills the two quantities and the IT-hardware price; Staff and Network leave the preset as rows to add (DCCOH19B-Q7-1), so the user types only the GPU-hours price.
- [x] `template-journeys.mjs --mode full` gains the CI step (types demo revenue prices, DCBC-REV-PRICE-1) dropped from template-e2e 31: Investment case built from the preset, NPV shown (`bc-kpi-project_npv`), with a deliberate break shown failing. #2634: DEMO revenue price, NPV shown, and the negative control (kW per GPU 0 refused, nothing saved), shown failing on a throwaway branch with the refusal removed.

## Likely files

`pypsa-gui/frontend/src/pages/results/investment/InvestmentCaseRunPanel.tsx`, `pypsa-gui/frontend/src/layout/AppHeader.tsx` (`runSolveRequest`), `pypsa-gui/frontend/scripts/template-journeys.mjs`.
