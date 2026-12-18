# Results workbook: the Overview opex and the reconciliation note disagree with the Capacity expansion sheet

Status: done (#2499)
Severity: major
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

In the same workbook (all-tabs and default export, H2 hub and data-centre templates, solved and with the investment case run) the Overview sheet reports Opex 0.109 M EUR (H2 hub) and 5.97 M EUR (data centre), while the Capacity expansion sheet of the same file reports Opex 1.29 M EUR and 42.19 M EUR. The Overview total system cost (9.02 / 44.40 M EUR) therefore does not equal its own annualised capex + opex; the data-centre residual is 36.2 M EUR of 44.4 M. The reconciliation row's note says the residual is storage charging, curtailment penalty and lost load, which is not true here: the missing cost is the grid-supply generator and the energy-import commercial component (the `grid` carrier shows LCOE 0 on the Overview). A reader taking the Overview as the headline sees opex understated by 80% for the data centre.

Why it matters: it is the first sheet of the file a finance reader opens; the note names a cause that is not the cause.

Suggested fix: build the Overview opex from the same `cost_breakdown` rows as the Capacity expansion sheet (generator opex incl. `grid`, commercial components), or name the grid purchases in the reconciliation note and show them as their own row. Results readers are owned by PG 14 (#2409), so this is filed, not fixed.

## Triage (2026-12-09)

Confirmed a plain bug, no owner call: the templates' `grid_supply` keeps its hourly price in `generators_t.marginal_cost` (static 0), and `services/compare/economics.py` read only the static column, so `economics_by_carrier` (the Overview's opex) booked grid purchases as 0. Solved `eh_h2_hub`: grid opex 0 vs `cost_breakdown` opex 4.42 M EUR, all grid. Fixed in #2499 with a red-then-green test. Follow-up: the LCOH input VOM (`services/results/lcoh.py`, `economics.py` ~724) still reads the static column.
