<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 A shunt (capacitor bank or reactor) cannot be added in the app

Status: needs-triage
Review: GK A + UX
Blocked by: none
Size: S-M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

An imported shunt can be edited, but nothing creates one.

## Evidence

- pypsa-gui/frontend/src/api/network.ts:238 `createShuntImpedance` has no caller
- .scratch/project-workflow/workspace-reconciliation.md:800 (P1)

## User impact

Compensation cannot be modelled on the canvas unless it was imported.

## Proposed fix

Add it to the asset palette and the create form.

## Acceptance criteria

- [ ] A user adds a capacitor or a reactor, and the load flow uses it.
