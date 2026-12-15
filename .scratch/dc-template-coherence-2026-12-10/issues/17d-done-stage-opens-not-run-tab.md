<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A Done stage opens a "Not run yet" tab

Status: ready-for-agent
Blocked by: none
Type: bug
Review: UX
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: [17b](17b-stepper-real-chain-shots.md) findings; UX (51) review of PR #2775.

## Problem

On a fork whose chain says Reliability and Capacity planning are Done, their links open Results tabs that read "Not run yet" (the open project holds no solved result). The pill and the tab disagree (rule ai). Evidence: `../shots/17b/link-guided-capacity-back-to-results.small.png`, `link-expert-adequacy-back-to-stepper.small.png`. Needs a design call before building: say on the tab where the chain's result was produced, link a stage only when its tab has a result, or show the stored result.

## Acceptance criteria

- [ ] Decide the rule with UX and the owner (ask as options through the coordinator).
- [ ] A Done stage and the view it opens never contradict each other.

## Likely files

`frontend/src/components/studyChain/StudyChainStepper.tsx`, the Results tabs
