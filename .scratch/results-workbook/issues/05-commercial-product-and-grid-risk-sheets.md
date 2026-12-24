<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 Bill, Contracts, Products and Grid risk have no workbook sheet

Status: needs-triage
Review: GK B
Blocked by: guided-results 23, 24
Size: M
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

The workbook picker lists these views; the file then says "not exported to Excel yet". The tabs have no CSV. Issue 02 asked for every view and was finished before these tabs existed.

## Evidence

- pypsa-gui/backend/services/results_workbook/__init__.py:239-242
- pypsa-gui/backend/services/results_workbook/: no builder registers `bill`, `contracts_revenue`, `products` or `grid_risk`

## User impact

What the site pays, sells and makes cannot be exported.

## Proposed fix

One builder per view, from the same facts the tab uses.

## Acceptance criteria

- [ ] Each of the four views has a sheet whose figures equal its tab, including an incomplete bill's missing total.
