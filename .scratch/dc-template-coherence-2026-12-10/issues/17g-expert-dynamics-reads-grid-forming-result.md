<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Expert Dynamics reads the Grid-forming result

Status: done
Blocked by: none
Type: bug
Review: UX
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: [17d](17d-done-stage-opens-not-run-tab.md) follow-up.

## Problem

In Expert the Dynamics stage link opens the Grid-forming tab but decided "holds the result" from the solve status. A solved project with no Grid-forming result linked to a tab that reads "Not run yet" (rule ai).

## Acceptance criteria

- [x] Expert's Dynamics reads what the Grid-forming tab renders: the grid-forming recommendation or a control proposal that has run.
- [x] A solved project with no such result shows the neutral line (17D-COPY-2) and no link.
- [x] Stepper tests for both cases in Expert.
- [x] Expert shots in `../shots/17g/`.

## Likely files

`frontend/src/components/studyChain/StudyChainStepper.tsx`
