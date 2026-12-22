<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 14 P9c: report, workbook, chat, finance

Status: needs-info; waits for 08, 09
Size: M
Review: GK app, UX, finance gatekeeper
Blocked by: 08, 09

**Goal:** Every other place tells the same result.

**Files:** `services/reports/chapters.py`, `results_workbook/`, chat fragments, `services/finance/`.

## Conditions

1. All read the one stored result; none calculates its own.
2. An out-of-date result says so everywhere.
3. Finance takes the chosen units with their purchase years, first dimensioning on its own line.
4. Wherever "Validated" stands, the fixed list of effects without a size stands in the same place (VALIDATED-1).

## Tests, each with a mutant that fails it

- The same figure on page, report, workbook and chat, for each template.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | works |
| Data centre, staged | works |
| Microgrid | works |
| Microgrid, staged | works |
| Hybrid plant | blocked until library and plant share a money year |
| Hydrogen | works |
| Hydrogen, staged | works |
| Ammonia, staged | works |
| Concentrator, staged | works |
