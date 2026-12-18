<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A Done stage opens a "Not run yet" tab

Status: done (2026-12-18): merged in #2805 (17D-COPY-2 neutral no-result line, commit 809e0e9a).
Blocked by: none
Type: bug
Review: UX
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: [17b](17b-stepper-real-chain-shots.md) findings; UX (51) review of PR #2775.

## Problem

On a fork whose chain says Reliability and Capacity planning are Done, their links open Results tabs that read "Not run yet" (the open project holds no solved result). The pill and the tab disagree (rule ai). Evidence: `../shots/17b/link-guided-capacity-back-to-results.small.png`, `link-expert-adequacy-back-to-stepper.small.png`. Needs a design call before building: say on the tab where the chain's result was produced, link a stage only when its tab has a result, or show the stored result.

## Acceptance criteria

- [x] Decide the rule with UX and the owner (ask as options through the coordinator). Decided: 17D-COPY-1.
- [x] A Done stage and the view it opens never contradict each other.

## Owner decisions

| ID | Date | Decision |
|---|---|---|
| 17D-COPY-1 | 2026-12-16 | Link a Done stage only when this project's tab holds the result; otherwise show a muted line instead of the link: "Ran 2026-12-10, in the project this one was copied from" (the stage's own run date). Stepper only: do not copy results, do not load the parent's run, do not reset the chain on copy. |
| 17D-COPY-2 | 2026-12-17 | Supersedes the wording of 17D-COPY-1: always show the neutral muted line "Ran <date>. Its result is not in this project's Results." with no link and no "copied from" claim; no backend copy marker (nothing tells the stepper a project is a copy). |

## Likely files

`frontend/src/components/studyChain/StudyChainStepper.tsx`, the Results tabs
