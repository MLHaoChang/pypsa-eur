<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 — What the peak hour that decides the reserve margin costs

Status: needs-triage
Rank: C
Blocked by: 07
Gated: GK A
Likely files: pypsa-gui/backend/services/solver/margin_flow.py; pypsa-gui/backend/services/adequacy/report.py; pypsa-gui/frontend/src/pages/results/ReserveMarginPanel.tsx
Type: feature

## What

The peak hour that is covered least decides the margin (MARGIN-HOUR-1), so one unusual hour can make the solve build more. The results name that hour, the next hour with another cause and the price of the last MW. They don't say what the hour costs in all: the price holds for one MW, and the plan can change shape when the hour is left out.

## Direction

A second solve without that hour, only when the user asks for it, never in every solve. The results then show the difference in total cost and in the sizes built. Leaving out the hour is for this comparison only. It doesn't change the plan or its margin.

## Acceptance

- On a site where a cable is shut in one peak hour, the shown cost equals the difference of two solves made by hand.
- Without the request no solve takes longer.
- The result says which hour was left out.
