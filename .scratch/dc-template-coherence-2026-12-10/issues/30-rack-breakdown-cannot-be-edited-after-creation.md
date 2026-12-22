<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 30 The rack breakdown can only be entered at creation

Status: needs-triage
Review: GK A + UX
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

DC-COH-D1 keeps template and location in the create form and moves data-centre inputs to the section 4 card. The form still holds racks and campus layout, and racks cannot be changed later. Issue 05 is marked done.

## Evidence

- pypsa-gui/frontend/src/pages/hubDesign/cards/DcLoadForm.tsx:98-130
- pypsa-gui/backend/services/dc_load_update.py:71-86 `PATCH_KEYS` has `layout` and no racks

## User impact

A user who skips or mistypes the racks must recreate the project.

## Proposed fix

Make racks editable on the section 4 card. Whether both sections leave the create form is the owner's call, since DC14-DU-1 put the layout there.

## Acceptance criteria

- [ ] Racks can be edited after creation, with one undo step.
