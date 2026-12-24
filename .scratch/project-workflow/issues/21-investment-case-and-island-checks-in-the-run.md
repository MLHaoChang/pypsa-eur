<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 Scope cards call the investment case and island checks "not yet available"

Status: needs-triage
Review: GK A + GK B + UX
Blocked by: none
Size: L
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

The scope cards mark both as not yet available, though each runs from its own panel. Slice W4b, one Run for all kinds, never got an issue. Process detail, load flow, SCLOPF and dynamics read the same.

## Evidence

- pypsa-gui/backend/services/flow_scope.py:112-131 `NOT_YET`
- .scratch/project-workflow/workspace-reconciliation.md:795 (W4b)

## User impact

Users think two finished studies do not exist.

## Proposed fix

First slice: say where each study runs today, with a link. Then one PR per run kind.

## Acceptance criteria

- [ ] No option reads as unavailable while the app can run it elsewhere; it links to the place.
- [ ] Each kind added to the Run has its row in the separability matrix.
