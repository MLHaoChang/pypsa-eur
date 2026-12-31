# Expert: inputs

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

All 84 functions of this task are also in tasks 45 to 48 and 50 (steps 2, 4, 5, 6, 8 and 10): fields, parts, the one time series editor and their tests are built there. This task arranges them under "Inputs" of the Expert tree and removes what is left of the old Expert pages.

**Files today (what may still be alive when this task starts):** the Expert entries of `pages/ModelHorizon.tsx`, `TimeSeriesManager.tsx`, `LoadProfileManager.tsx`, `pages/economics/`, `pages/commercial/`, the editors of `pages/results/investment/`, `pages/results/CommonCauseSection.tsx`, `MaintenanceSection.tsx`, `StressScenarioEditor.tsx`. Each is deleted by its Guided task; anything of them still imported is deleted here.

**New in `pages/expert/inputs/`**

| Tree node (section of `functions.tsv`) | Shows | Same fields as | Functions |
|---|---|---|---|
| Years and hours | years, stages, time step, window, weights, sample weeks, weather year | step 2 (task 45) | B01 to B07, B09, B10, B11, B46 |
| Demand and growth | needs and products, energy types, growth per interval, demand response, critical parts | steps 4 and 5 (task 46) | A12, A16, A20, B08, B12, C08, D38, D62, E16, N07 |
| Time series | `series/SeriesList` and the one editor, with every generator, upload and pending profile | step 6 (task 47) | A28, B16 to B25, B30, B31, B33 to B40, B42 to B45, B47, E10, H70 |
| Prices and contracts | tariff, price series, contracts, market pack, reserve products, connection agreement, cost falling over the years | step 8 (task 48) | A71, E02 to E09, E11 to E15, E17 to E20, E22 to E24, E32, E40, E64, N08 |
| Failures and service | failure data per kind and per unit, ranges, ledger of sources, common causes, maintenance, grid outages, events, stress cases, own risk rows | step 10 (task 50) | B27, D16, D24, D46 to D50, D65, E41 |

Expert arrangement: each node is one main view with a `ui/DataTable` where there are many rows (needs, contracts, units with failure data) and the properties on the right for the selected row; all rows open by default ("Expert opens all of them"); technical terms in brackets (EXPERT-TERMS-1). No field, text or store of its own.

**States:** as in the Guided tasks; in addition a node with nothing in it (says what to add and where), and many rows.

**Tests:** for every field of these five sections: one place in Expert, the same stored value and the same text key as in Guided (one test over `texts/fields.ts` and `functions.tsv`); a value changed in Expert shows in Guided and on the card without reload; the series editor opened from Expert is the same part as from Guided and Back returns to the Expert node; a table edit follows the rules of task 60's `UnitTable`; nothing of the old Expert input pages is imported any more (`ui/oldParts.test.ts` at zero for them).

**Pictures:** each node for two templates, light and dark; beside its Guided step, to show the same values.

**Slices:** (1) Years and hours, Demand and growth, about 1,100; (2) Time series node and Failures and service, about 1,200; (3) Prices and contracts with its tables, about 1,400.

**Waits for:** task 60, and for each node its Guided task (45, 46, 47, 48, 50).

**Depends on the owner's approval of the redrawn pages:** only the arrangement of each node (table and properties, or a form). Everything else follows the Guided orders.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** ExpertSeries. Tree under Inputs: Site and grid rules, Years, Needs and growth, Time series, Connection and area, Prices and contracts, Money. Time series: groups Needs and products, Weather, Prices, Outages and maintenance; the editor of order 47 with the price fields (Average, Peak price from / until, Peak above average, Ups and downs).
