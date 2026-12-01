<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 63 — Guided Operation tile: "Not run yet" while the optimisation runs, "Solved" after an edit

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S
Source: UX 35's review of #2158 (template-e2e 27), follow-up, not blocking.
Severity: misleading state
Journey fit: run → results, every template.

## What

In Guided section 10, "The whole picture" → Operation → "Hour-by-hour operation":

- while the optimisation runs, the tile reads "Not run yet" ("The hour-by-hour dispatch has not been solved."), not
  the running state;
- after an edit following a solve, it still reads "Solved", where the net revenue beside it reads "Out of date".

Shots: `.scratch/template-e2e/shots/27/27-s10-lopf-running.small.png`, `27-s10-out-of-date.small.png`.

## Acceptance

- While the optimisation runs, the tile shows the running state (#2140's standing ruling: the true state, never
  "Not run yet").
- After an edit, it reads "Out of date: the inputs changed after the last run. Run again to see the figures." (ag),
  from the same current/stale rule as the net revenue.
- Tested for a load template and the IPP.
