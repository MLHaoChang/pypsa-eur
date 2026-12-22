<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 80 Battery degradation and lifecycle cost are computed but no screen shows them

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

The investment case returns a `lifecycle_cost` block, with the battery replacement year and the parameters behind it. The view leaves it out until "the study chain's views" exist. Those issues are done and the block is still left out.

## Evidence

- pypsa-gui/backend/services/study_chain/lifecycle_cost.py:290-292
- pypsa-gui/frontend/src/pages/results/investment/InvestmentCaseView.tsx:423-425 omits `lifecycle_cost`

## User impact

A user cannot see when the battery is replaced or what wear costs.

## Proposed fix

Show the block: one line in Guided, the parameters with their sources in Expert.

## Acceptance criteria

- [ ] Guided says when the battery is replaced and Expert lists the parameters with their source.
- [ ] A case with no battery shows neither.
