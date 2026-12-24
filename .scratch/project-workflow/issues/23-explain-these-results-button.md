<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 "Explain these results" has a backend but no button

Status: needs-triage
Review: UX + GK B
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

The backend merged in #578. The results header reserves a place for the button and leaves it empty. Site 3D has its own version. The companion idea, "Walk me through this card" (H1), is not built.

## Evidence

- pypsa-gui/frontend/src/pages/results/GroupHeader.tsx:28-30: "the slot stays empty"
- .scratch/project-workflow/card-workspaces.md:388-401

## User impact

The feature cannot be reached from Results.

## Proposed fix

Mount one button per results group.

## Acceptance criteria

- [ ] Each results group offers the button when chat is on, and nothing when it is off.
