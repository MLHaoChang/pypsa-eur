# All results: money

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/results/Economics.tsx` (1,481), `Prices.tsx` (600), `BillTab.tsx`, `ContractsRevenueTab.tsx`, `InvestmentTab.tsx`, `commercialResults.tsx`, `CostReasons.tsx`, `Co2LimitRefusal.tsx`, `GridExtensionCard.tsx` (481), `TornadoChart.tsx`, `costBasis.ts`; `pages/results/investment/` views: `InvestmentCaseView.tsx`, `PartyView.tsx`, `PartyNpv.tsx`, `PartyScenarios.tsx`, `RevenueByStream.tsx`, `CaptureTable.tsx`, `ValueFlowsView.tsx`, `SensitivitiesSection.tsx`, `WithoutOwnerLine.tsx`, `cellLife.tsx`, `businessCaseReport.ts`, `financeModel.ts`, `valueFlows.ts`, `endValueReasons.json`, `investmentCaseNeeds.ts` (its editors go with task 48 and 51, its run panels with task 63); `pages/decision/Robust.tsx`, `Options.tsx`, `WhyHow.tsx`; `pages/hubDesign/cards/BusinessCaseTile.tsx`, `CommercialCard.tsx`; `pages/economics/AssetCostsTable.tsx` (inputs, task 48).

**New in `pages/result/money/`; one money result with both views (task 39), printed from the result record; the page adds, discounts and converts nothing**

| Page of the group | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `Investment` | investment per year and per unit, with money year; "share" bars scaled to the whole investment; cost of each unit and group, cost of electricity and of hydrogen or ammonia; the cost of energy not supplied beside it | G26, E61 | `Economics.tsx`, `CostReasons.tsx` |
| `ProjectView` | headlines, cash flows and debt; the figure without end value always beside the one with it, and why an end value is missing; electrical equipment taken in as the owner's investment | E50, E51, E60, N10 | `InvestmentCaseView.tsx`, `InvestmentTab.tsx`, `BusinessCaseTile.tsx` |
| `OwnerView` | one party after loans and tax: result and cash against "do nothing"; the party across scenarios and sensitivity runs; who pays whom | E48, E53, E54 | `PartyView.tsx`, `PartyNpv.tsx`, `PartyScenarios.tsx`, `ValueFlowsView.tsx` |
| `BillAndRevenue` | tariff bill per period; contract payments and export revenue; revenue by stream and capture prices; electricity prices and what drives them | E45, E46, E52, G25 | `BillTab.tsx`, `ContractsRevenueTab.tsx`, `RevenueByStream.tsx`, `CaptureTable.tsx`, `Prices.tsx` |
| `Sensitivities` | what moves the result most (bars); break-even price; break-even distance of a grid extension; best system per supply architecture and over two variables; each only from calculated cases | C22, C23, C24, C25, E55, E59 | `SensitivitiesSection.tsx`, `TornadoChart.tsx`, `GridExtensionCard.tsx` result part, `pages/decision/Robust.tsx`, `Options.tsx` |

The budget and CO2 price of steps 12 and 13 are shown here with "kept" or "missed". Expert placement in the same slice (rule 12). Finance reads every slice.

**States (never hidden):** no money result (which inputs are missing, named, with a link to step 13); project view present, owner view not (said why); out of date (one mark naming what changed; no figure presented as current); "not established" with its reason, never 0; a line without a price left out of the total, with why; whole-unit solve (prices "not available"); end value missing (the reason from the record); figures in another money year (said with the year); sensitivities partly run (failed cases shown, nothing ranked across them); identical figures in two views (a note why).

**Tests** (R8): one cost for one design everywhere (the investment on this page equals the answer's figure, the equipment table's sum, the report and the workbook, for three templates); every figure equals the record and none is recomputed (source test: the page files hold no arithmetic on money); the figure without end value stands beside the one with it wherever the result is shown; a missing figure reads "not established" with a reason; an unpriced line is not in the total; a negative amount puts the minus before the currency and there is one money formatter; cost of electricity and a contract price are labelled apart; "share" bars sum to the whole investment; out of date draws no sensitivity. The server parity checks inside today's `BillTab` and `ContractsRevenueTab` tests move to `texts/` before those tests are deleted.

**Pictures:** each page for a data centre with loans and for wind and solar with battery; with and without end value; out of date; Guided and Expert; light and dark.

**Slices:** (1) `Investment`; deletes `Economics.tsx`, about 1,400; (2) `ProjectView` with N10; deletes `InvestmentCaseView.tsx`, about 1,300; (3) `OwnerView`, about 1,300; (4) `BillAndRevenue`; deletes `BillTab.tsx`, `Prices.tsx`, about 1,400; (5) `Sensitivities`, about 1,300.

**Waits for:** task 53, task 39 (one money result, both views), task 12. Slice 1 can be built on today's cost figures once they are in the record.

**Depends on the owner's approval of the redrawn pages:** the pages of the group, which figures lead, the look of cash flows and bars. One cost everywhere, both views and the figure without end value do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet):** drawn only as the closed rows "Cost over the lifetime", "Low and high prices", "What would a stricter goal cost?" and Expert's Results node Money; no picture of the detail yet.
