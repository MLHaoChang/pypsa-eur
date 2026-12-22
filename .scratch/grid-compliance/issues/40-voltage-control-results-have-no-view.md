<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 40 The campus voltage-control results have no view

Status: needs-triage
Review: GK A + UX
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

The campus study computes the P-Q chart and voltage-control verdicts and returns them. No campus screen reads them, though the release note says the scorecard gained the rows.

## Evidence

- pypsa-gui/backend/services/campus_electrical_service.py:1193 returns `voltage_control`
- pypsa-gui/frontend/src/pages/CampusElectricalPanel.tsx and pypsa-gui/frontend/src/api/campusElectrical.ts have no reader of it (the one match, in the power-architecture comparison, is another field)
- doc/release-notes.d/claude-gc-02-voltage-control.md

## User impact

The user cannot see whether the campus meets its reactive-power requirement.

## Proposed fix

A section on the campus panel and rows in the scorecard.

## Acceptance criteria

- [ ] A campus run shows its P-Q chart and one verdict per criterion, in Guided and Expert.
