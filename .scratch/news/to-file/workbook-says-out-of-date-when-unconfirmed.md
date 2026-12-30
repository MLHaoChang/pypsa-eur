<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 — The results workbook says "Out of date" where the business-case card says "Unconfirmed"

Status: ready-for-agent
Size: S
Blocked by: 05
Gated: UX
Likely files: pypsa-gui/backend/services/results_workbook/business_case.py
Type: task

## What

`business_case_text` treats a report whose state cannot be told (`stale` is None) as out of date. The card says "Unconfirmed" for the same report. The workbook hides the figures in both cases, so no wrong figure is read. Found in the UX review of issue 05.

## Acceptance

- For `stale` None the workbook says "Unconfirmed" with the card's cause, and still shows no figures.
- For `stale` True it says what it says today.
