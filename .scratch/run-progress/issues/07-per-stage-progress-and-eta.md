<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 Run progress shows no stages and no time per stage

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

Slice 5 of the spec asks for per-stage progress and a time estimate. All five issues are done and none covers it. The "Re-running" tag of slice 4 was not found either.

## Evidence

- .scratch/run-progress/spec.md:54-56
- pypsa-gui/frontend/src/utils/runStatus.ts:35-70 gives "Solving", "Running" or "Studying"

## User impact

A long campus or grid run says only "Running".

## Proposed fix

Serve the stage from the runners that know it, and show it in the header strip.

## Acceptance criteria

- [ ] A campus run and a grid study name their current stage and stage count in the header.
- [ ] No time is shown for a stage with no history.
