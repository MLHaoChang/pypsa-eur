<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Guided stepper "Control ›" lands nowhere

Status: ready-for-agent
Blocked by: none
Type: bug
Review: UX
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: [17b](17b-stepper-real-chain-shots.md) findings; UX (51) review of PR #2775.

## Problem

Names first in the hand-off: #2733's Guided decision is not met on master. The link scrolls to `[data-testid="hub-chapter-control"]` (`StudyChainStepper.tsx:124`), which nothing renders (`ChaptersSection.tsx:136` makes `hub-chapter-<tile id>`; Control is only the operation tile's line `hub-chapter-operation-control`, shown when Control is in scope). `querySelector` returns null and the click does nothing. The unit test mocks the element. Evidence: `../shots/17b/link-guided-control-inert.small.png`.

## Acceptance criteria

- [ ] Guided "Control ›" lands on the block that holds Control, by request-then-scroll (the element may not be mounted yet).
- [ ] When Control is out of scope the stage shows no link.
- [ ] A test renders the real chapters section, not a mocked element.

## Likely files

`frontend/src/components/studyChain/StudyChainStepper.tsx`, `frontend/src/pages/hubDesign/ChaptersSection.tsx`
