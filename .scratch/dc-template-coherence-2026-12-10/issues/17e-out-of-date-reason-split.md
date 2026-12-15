<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Stepper: out-of-date reason split into cause and waiting-on

Status: ready-for-agent
Blocked by: none
Type: enhancement
Review: UX
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: [17b](17b-stepper-real-chain-shots.md) findings; UX (51) review of PR #2775.

## Problem

A stage that is out of date reads as one chained sentence: "Out of date: the network changed since it ran and Load and load-side BESS is not up to date, Time base is not up to date and Reliability (RAM) is not up to date." (`../shots/17b/midway-expert-light.small.png`). It is hard to scan.

## Acceptance criteria

- [ ] Two lines: "Out of date: the network changed since it ran." and, when upstream stages are out of date, "Waiting on: A, B, C." with stage names from the shared word map.
- [ ] Guided and Expert agree; the unit tests cover both lines.

## Likely files

`frontend/src/components/studyChain/StudyChainStepper.tsx` (`becauseWords`, `outOfDateSentence`)
