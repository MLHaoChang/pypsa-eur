<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Investment case Excel export carries a stale case with no out-of-date mark

Status: ready-for-agent
Severity: medium
Area: E2E 1, data centre, Guided (2026-12-22)

## What happened

From the code review, reproduced through the test client on the staged template, not clicked in the app: run the case, change a load, export. The GET says stale (dispatch, inputs changed). The .xlsx has the old NPV and IRR with a fresh "Generated at" and no word about it. The screen, the report and the results workbook all say it.

## Cause

`routers/results.py` investment_case/export.xlsx and `services/finance/export_xlsx.py` never read the staleness.

## Suggested fix

Write the staleness on the About and Summary sheets.
