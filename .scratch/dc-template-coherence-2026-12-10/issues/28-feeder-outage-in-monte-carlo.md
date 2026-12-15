<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 The Monte Carlo resolves the single-feeder outage, so the LOLE row can pass on one measure

Status: ready-for-agent
Type: enhancement
Model: Opus. Review: GK A (adequacy engine); UX if a visible sentence changes.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Source: owner decision DCCOH03-Q3-1 (2026-12-15), answering the DC COH 03 acceptance item 3 question (#2642).

## Problem

DC COH 03 (#2642) kept the readiness LOLE row at Warn while a single-feeder bound holds the certification (GK R1, GK A's option B). The Monte Carlo expected shortfall does not include the outage of a feeder that is the only supply to a pocket (an IT bus behind one site transformer, for example); that pocket's hours are reported as a separate bound "that the study did not resolve". So the row can read Warn while the expected shortfall is under the goal, and the user sees two measures.

## What

Model the outage of a single-feeder pocket's feeder inside the Monte Carlo (its failure and repair from the component reliability data the study already holds, plus the pocket's own backup where one is modelled), so the expected shortfall includes those hours and the separate unresolved bound is no longer needed for that pocket.

## Acceptance criteria

- [ ] The Monte Carlo samples the feeder outage for each single-feeder pocket and the expected shortfall (and its CI) includes the resulting hours; a hand-oracle test on a one-feeder pocket with a known failure rate and repair time matches the analytic expectation within the CI.
- [ ] When every pocket is resolved this way, the readiness LOLE row passes or fails on the expected value against the goal (no second verdict), and the Guided verdict and the eh_review finding stop naming unresolved hours for those pockets.
- [ ] A pocket the study still cannot resolve (no reliability data) keeps today's wording and Warn.
- [ ] Run time stays within the study's current budget on the staged DC template (state the before/after times in the PR).
- [ ] Tests: one pocket, two pockets, a pocket with backup, a pocket without data.

## Likely files

`backend/services/adequacy/critical_feeders.py`, `eh_study.py`, `grid_readiness.py`, `eh_review.py`, `frontend/src/pages/hubDesign/headline.ts`.

## Related

Issue 21 (eh_review feeder-bound wording) touches `eh_review.py` too: land 21 first, or take it into this package.
