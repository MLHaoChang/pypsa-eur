<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Stepper: "Failed: stopped." in words

Status: ready-for-agent
Blocked by: none
Type: enhancement
Review: UX
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: [17b](17b-stepper-real-chain-shots.md) findings; UX (51) review of PR #2775.

## Problem

A stage whose last attempt was stopped reads "Failed: stopped." (`../shots/17b/failed-guided-light.small.png`). The reason is a code shown as is.

## Acceptance criteria

- [ ] The stopped reason reads "Failed: the run was stopped."
- [ ] Other reasons keep a sentence, never a bare code.

## Likely files

`frontend/src/components/studyChain/StudyChainStepper.tsx`
