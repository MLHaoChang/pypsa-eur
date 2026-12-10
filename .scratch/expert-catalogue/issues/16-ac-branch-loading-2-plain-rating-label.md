<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 Plain rating label for the AC branch loading answer (`ac-branch-loading/2`)

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX + GK B
Blocked by: none
Size: S
Source: expert-catalogue 12 (PR for `branch-loading/2`), GK B review.

## What

`ac-branch-loading/1` is on master (AA-13), so its `ac_branch_rating` label ("Rating (s_nom_opt if extendable, else s_nom)") is frozen (AA-V1-CHANGE-1). Ship the plain label "Rating (as sized by the optimiser, else as set)" as `ac-branch-loading/2` beside it, the way issue 12 did for `branch-loading/2`: new profile, routing of new "AC loading" requests, `PREDECESSORS`, `EVERY`/scope lists, frontend profile lists, pilot case, oracle pins.

## Acceptance

- `/1` stays byte-for-byte in `assurance_contracts.v1.json`; the additive test passes with full history.
- Raw-name scan of the AC loading answer is 0.
