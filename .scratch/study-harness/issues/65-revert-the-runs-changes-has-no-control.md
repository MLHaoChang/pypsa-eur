<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 65 "Revert the run's changes" is built but cannot be reached

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

The hand-off step builds a revert preview and stores it on the run. The release note says the user applies it on a card. No route returns it and no screen shows it.

## Evidence

- pypsa-gui/backend/harness/run_handoff.py:397-487
- pypsa-gui/backend/services/run_monitor.py:157-181 and pypsa-gui/backend/services/assistant_tasks.py:1132-1165 do not return it

## User impact

After an automated run, the user cannot undo its edits in one step.

## Proposed fix

Return the preview in the run view and offer it as the existing edit card.

## Acceptance criteria

- [ ] After a run that made edits, the user previews and applies the revert, and the rows changed by hand are listed.
