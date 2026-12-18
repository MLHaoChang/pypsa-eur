<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One reliability verdict that agrees with its tiles

Status: done
Type: enhancement
Model: Opus. Review: GK B + UX.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 4, stall S16. Shots: `../shots/dc-12-guided-results-light.small.png`, `../shots/st-08-guided-results-light.small.png`.

## Problem

Guided §10 Results on both templates:
- Verdict: "Not decided: IT bus could be cut off up to … h/yr while Site transformer is out … over the … h/yr goal", with a figure many times the goal. This is an N-1 bound for one outage.
- The tile under it: "Expected shortfall … h/yr … Under goal", a fraction of the goal on the single-year template and zero on the staged one. This is the Monte Carlo mean.
- The chart axis labels the goal with a different figure from the text (about a fifth higher).
- Expert grid readiness: "Warn: Loss of load expectation within the reliability goal … Project: 0 h/yr over <n>.000000000000004 year(s)", a Warn at a value under the goal, with a float artefact in the year count.
- Reliability is framed three ways: Goal "Allowed shortfall (hours per year)", Three futures "Availability target (%)", the front "Reserve margin (%)".

A first-time user reads the verdict and the tile as contradictory.

## Acceptance criteria

- [ ] The verdict sentence names which measure decided it (worst single outage vs expected over the year) and the tile under it uses the same measure, or the verdict leads with the expected value and the single-outage bound follows as "Worst single outage: …".
- [ ] The goal reads the same in the text and on the chart axis.
- [ ] The readiness LOLE row passes when the value is within the goal, and the period count prints as a whole number.
- [ ] The front's lever is labelled against the Goal ("Allowed shortfall") or links "Set in Goal ›"; the Three futures availability target shows its h/yr equivalent.
- [ ] Shots of §10 in Guided and Expert, light and dark.

## Likely files

`frontend/src/pages/hubDesign/cards/ResultsCard.tsx`, `frontend/src/pages/results/chapters.ts`, `services/adequacy/grid_readiness.py`, `frontend/src/pages/results/AdequacyTab.tsx`, `frontend/src/pages/results/front/FrontView.tsx`.

## Comments

- 2026-12-15, coordinator: done with #2642. Acceptance item 3 settled by owner decision DCCOH03-Q3-1: the readiness LOLE row keeps Warn while a single-feeder bound holds the certification (GK R1), both measures are named, and the engine work that lets the row pass on one measure is issue 28.
