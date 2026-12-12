<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Run-entry follow-ups from te 17

Status: done
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S
Type: task
Source: te 17 hand-off, brief v28 (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- `useGoalStudy` runs on every project, not only the ones with a goal; scope it.
- UX notes: the "3 notes" pill wraps onto two lines.
- UX notes: "Cannot run yet:" ends with a colon and no list follows when there is one reason.

## Comments

- Done: `useGoalStudy(enabled)` reads nothing in the header unless the project has a goal study (`studyEntry.hasStudy`); the "N notes" pill already carried `whitespace-nowrap` on master (a test now pins it); the tooltip reads "Cannot run yet. <reason>".
