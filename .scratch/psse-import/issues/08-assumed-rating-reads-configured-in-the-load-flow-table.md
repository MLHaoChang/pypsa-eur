<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 An assumed branch rating reads as "configured" with 0 overload hours in the Load flow table and CSV

Status: needs-triage
Review: GK A + UX
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

For a branch with no rating in the imported file, the API assumes one, sets the at-limit and over-limit hours to zero and labels the row. The Load flow table and its CSV ignore the label.

## Evidence

- pypsa-gui/backend/services/loadflow_summary.py:349-350 zeroes the hours and :374-376 adds `rating_assumed` and `rating_label`
- pypsa-gui/frontend/src/pages/results/BranchLoading.tsx:55-90 prints `rating.basis` and the zero hours; no frontend file reads `rating_label`

## User impact

A user can take an unrated line as safe.

## Proposed fix

Show the label beside the rating and "not judged" for the two hour columns, in the table, the CSV and Asset Detail.

## Acceptance criteria

- [ ] An assumed-rating row shows its label and no 0.00 overload hours, in the table and the CSV.
- [ ] A row with a real rating is unchanged.
