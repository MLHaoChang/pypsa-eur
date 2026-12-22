<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 Start and end years cannot be chosen when creating a project

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

E1-stages says the Builder shows the planning periods before Create. E1 built the backend and left the preview to package W2, which never got an issue.

## Evidence

- pypsa-gui/backend/routers/projects.py:2116-2145 accepts `planning` and refuses a set that does not build
- pypsa-gui/frontend/src/hooks/useCreateFromTemplate.ts:111 and pypsa-gui/frontend/src/api/projects.ts:362 send no `planning`; no other frontend file does

## User impact

A user cannot pick planning years for any staged example; only chat can.

## Proposed fix

Start and end year in the create form for the staged examples, with the resulting periods shown before Create.

## Acceptance criteria

- [ ] Entering years shows the periods the backend will build, then creates them.
- [ ] A refused set shows the backend's message and creates nothing.
- [ ] Leaving the fields alone creates the example as today.
