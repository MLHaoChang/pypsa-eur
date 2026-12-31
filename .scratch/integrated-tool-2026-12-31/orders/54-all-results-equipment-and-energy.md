# All results: equipment and energy

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today (under `pages/results/`):** `CapacityExpansion.tsx` (2,072), `Dispatch.tsx` (3,788), `DispatchStack.tsx`, `EnergyFlowsTab.tsx`, `energyFlows.ts`, `LoadShapeTab.tsx`, `loadShape.ts`, `StorageCycling.tsx`, `StorageHeatmap.tsx`, `Emissions.tsx`, `Curtailment.tsx`, `CurtailmentByCause.tsx`, `FuelRunHours.tsx`, `ProductsTab.tsx`, `ProductionTiles.tsx`, `DurationCurve.tsx`, `HourDayHeatmap.tsx`, `CarrierFilter.tsx`, `WindowSlider.tsx`, `filterContext.tsx`, `shared.tsx` (1,746), `asset/` (one unit in detail), the "Reference design" view inside `EhReferenceDesignPanel.tsx`; `pages/hubDesign/SectionHoldings.tsx`, `holdSummary.ts`; `pages/IntentComparisonSection.tsx` (battery from a connection intent).

**New in `pages/result/energy/`; every figure and series comes from the result record (task 12), nothing is computed on the page**

| Page of the group | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `EquipmentByYear` | units with size per year, new or existing, retired, cost; the same table as the closed row of task 53, here open with filters; what each part of the site holds | C29, C55, G15 | `CapacityExpansion.tsx`, `SectionHoldings.tsx` |
| `Operation` | hourly operation by kind of unit for the chosen window and year, stacked, with load; duration curve; hour-by-day picture; filter by energy type | G18, G04 | `Dispatch.tsx`, `DispatchStack.tsx`, `DurationCurve.tsx`, `HourDayHeatmap.tsx`, `CarrierFilter.tsx` |
| `EnergyFlow` | where energy goes over the year (the picture of task 53, here with its table); load shape | G19, G20 | `EnergyFlowsTab.tsx`, `LoadShapeTab.tsx` |
| `Storage` | cycles and charge level per store | G21 | `StorageCycling.tsx`, `StorageHeatmap.tsx` |
| `Emissions`, `Curtailment` | CO2 per year against the limit of step 12 ("kept" or "missed"); curtailed energy with its causes; fuel and run hours | G22, G24 | `Emissions.tsx`, `Curtailment.tsx`, `CurtailmentByCause.tsx`, `FuelRunHours.tsx` |
| `Products` | products and other energy types: made, bought, sold, stored, missed; process units and their on and off | G27, G28 | `ProductsTab.tsx`, `ProductionTiles.tsx` |
| `UnitDetail` | one unit: its series and figures, choice of what to show, export to Excel or CSV, default chart per kind saved; opened from the card (task 20) and from any table row | G29, G30, G31 | `pages/results/asset/` |
| `DesignView` | the design's redundancy, what could be changed (levers) and the backup plan; the battery a connection option needs | G36, G44 | that view of `EhReferenceDesignPanel.tsx` |

Charts use `ui/ChartFrame`; the guards `chartStandard` and `timeAxis` move onto it in slice 1, so that every chart is covered. Expert placement of each page comes in the same slice (rule 12); order 64 arranges the workbench.

**States:** no result; out of date (figures stay, dimmed, marked; exported pictures and files say so); a figure "not available" (whole-unit solve), "not modelled", "does not apply", each told apart and never 0; an hour without a value (said, never drawn as 0); a long window (thinned, said); several stages or the whole horizon; an earlier run; nothing curtailed, nothing emitted (a sentence, not an empty chart).

**Tests** (`../tests-replaced.md` R6, V18): no result of today is missing (one test walks today's tabs of this group and finds each figure on a new page, for three templates); every figure equals the record; unknown cost shows "not available" and no total is built on it; an all-zero series reads as a sentence; thinned axes say so; filters by window, year and energy type change charts and tables together; one unit's export equals its table and says "out of date" when it is; a tiny value is a bound, never 0.00; a saved chart choice survives bad storage.

**Pictures:** each page for data centre and hydrogen hub, Guided ("All results") and Expert, light and dark; out of date; "not available"; 1024 × 700.

**Slices:** (1) `EquipmentByYear`, chart guards onto `ChartFrame`; deletes `CapacityExpansion.tsx`, about 1,300; (2) `Operation`; deletes `Dispatch.tsx`, about 1,500; (3) `EnergyFlow`, `Storage`, about 1,200; (4) `Emissions`, `Curtailment`, `Products`, about 1,300; (5) `UnitDetail`, `DesignView`; deletes `pages/results/asset/`, about 1,300.

**Waits for:** task 53 (`ResultShell`, filters' data), task 12, task 13 slice 4 (`ChartFrame`).

**Depends on the owner's approval of the redrawn pages:** which pages the group has and their order, chart kinds, what stands in view on each. The figures, states and "nothing missing" do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet):** drawn only as the closed rows "Equipment by year", "What to build and what it costs" and "Hour by hour" of the result page and as Expert's Results tree (Overview, Energy); the detail pages behind them have no picture yet.
