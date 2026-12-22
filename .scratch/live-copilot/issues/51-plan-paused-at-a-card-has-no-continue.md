<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 51 A chat study plan paused at a card has no Continue button

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

COP-1 pauses a brief plan when the next step belongs to another card, and only the user's Continue lifts it. The only control that sends it is in the run monitor, which is mounted only for harness runs, and those never pause this way. The ordinary plan card offers Resume and Cancel, and Resume is refused at this pause.

## Evidence

- pypsa-gui/backend/services/assistant_tasks.py:394-402 pauses only when `task.run` is absent; :1191-1193 refuses with `task_pause_needs_user`
- pypsa-gui/frontend/src/components/runMonitor/RunMonitor.tsx:368-370 is the only sender of `continue_task_id`
- pypsa-gui/frontend/src/components/AssistantResultCard.tsx:176 mounts it only with `task.run`; :193-197 offers Resume and Cancel
- Issue 23 is marked done. Found by reading; not reproduced in the app.

## User impact

A study plan started in chat stops at its first card boundary with no way on.

## Proposed fix

Put "Continue to <card>" on the ordinary plan card, sending `continue_task_id`.

## Acceptance criteria

- [ ] A two-card plan reaches its second card through the button in a component test and a dispatch test.
- [ ] Resume is not offered while the plan is paused at a card.
