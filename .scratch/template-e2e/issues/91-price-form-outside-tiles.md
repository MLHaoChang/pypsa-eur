<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Prices outside the tiles keep the old "413.2 €/MWh" form

Status: done
Type: task
Review: UX
Size: S
Source: te 52 item 3 (PRICE-TILE-1), UX 48 plan condition (f), filed 2026-12-13

## What is left

Owner decision PRICE-TILE-1 made every price tile read "€ 413.2/MWh" (`utils/format.ts`
`kpiFigure`/`joinFigure`, te 52 item 3). Left unchanged, by scope:

- exports: CSV and workbook columns (unit in the header, "EUR/MWh");
- chat tool results (backend text);
- chart axis titles and tooltips ("€/MWh", e.g. `Prices.tsx`, `LoadFlow.tsx`) and table
  headers ("Mean €/MWh");
- the business-case "Revenue per capacity" tiles (`EUR/MW-year`, `kpiText` in
  `businessCaseReport.ts`), not a €/MWh, €/kg or €/t price.

## What is undecided

Whether any of these should read "€ <value>/<unit>" too; axis titles and column headers name
a unit, not a figure, so they likely stay.

## Outcome (UX-EASIER-1)

Tooltips, inline values and hints read "€ <value>/<unit>" (`utils/format.ts` `fmtPrice`) at their own decimals. Axis titles, column headers, input units, CSV exports and chat tool text keep the unit form.
