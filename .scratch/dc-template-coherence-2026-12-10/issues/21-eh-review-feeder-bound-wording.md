<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 The review finding still words the feeder bound as a cut-off, and reads a missing bound as 0

Status: needs-triage
Type: bug
Model: Sonnet. Review: GK A (adequacy engine).
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Source: GK A (52) on DC COH 03 (PR #2642), non-blocking follow-up.

## Problem

DC COH 03 (#2642) rewords the feeder bound in the Guided verdict and in the readiness LOLE note. It is now named as hours of the expected shortfall that the study did not resolve, after the expected value. A pocket with no recorded bound gets no number. `services/adequacy/eh_review.py` (about lines 197–205, the `certification_inconclusive` finding when `feeder_bound` is set) still:

- titles it "Certification not decided: <buses> could be cut off up to X h/yr while <feeder> is out", which reads as a single-outage figure;
- sums `_num(p.get("bound_h_per_year")) or 0.0`, so a pocket without a bound shows as 0 h/yr.

## Acceptance criteria

- [ ] The finding's title and text use the same measure as the Guided verdict: the expected shortfall against the goal first, then the unresolved hours behind the feeder.
- [ ] A pocket with no recorded bound gives no number, and the finding says the bound was not recorded.
- [ ] Tests cover one pocket, two pockets and a pocket without a bound. `plainWords.test.ts`'s sample sentence is updated if the title changes.

## Likely files

`backend/services/adequacy/eh_review.py`, its tests, `frontend/src/pages/hubDesign/plainWords.test.ts`.
