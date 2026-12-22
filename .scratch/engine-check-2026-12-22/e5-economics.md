<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5 · Economic assessment

Checked on master 0f35efbb. "By hand" means worked out from the inputs without calling the engine; the scripts are in `e5-scripts/` and expect their case files in `/tmp/e5/out` (made by `dump.sh <template>`). Paths are under `pypsa-gui/backend/`.

**Result.** The arithmetic of the investment case is right: nine templates rebuilt by hand agree year by year (the ageing lines were compared one by one, since they are the app's own estimate). The faults are in what reaches it and in how figures are named: 14 A, 2 B, 5 D.

## Findings

| No. | Rank | In one line |
|---|---|---|
| e5-01 | A | LCOE counts a loss on a financial contract as a cost of the plant |
| e5-02 | A, owner choice | LCOE divides part of the cost by all of the energy when there is a comparison site |
| e5-03 | A, owner choice | The fuel growth rate never reaches generator fuel |
| e5-05 | A | The opex sensitivity does nothing to a unit with a fuel curve |
| e5-06 | A | Start costs are counted for the modelled weeks, not the year |
| e5-07 | A | Equipment bought later gets a tax write-off that has closed by then |
| e5-08 | A | The market part of baseload and market-plus-premium contracts does not grow with the market |
| e5-10 | A | A contract's share is ignored when the contract changes dispatch |
| e5-11 | A | Cost per MWh of a genset leaves out no-load fuel, running-hour cost and starts |
| e5-12 | A, owner choice | Closing in the year operation starts gives the project a year for free |
| e5-14 | A | Plant that never runs shows a cost of 0 EUR/MWh |
| e5-19 | A, owner choice | The real LCOE is in closing-year money, labelled with the study year |
| e5-20 | A, owner choice | A contract on plant from a later stage loses its first years |
| e5-21 | A | Without a grid, ageing solar and wind cost nothing |
| e5-09 | B, owner choice | A physical contract on an exporting plant is paid twice |
| e5-13 | B | Results do not say that the discount rate and growth rates are assumed |
| e5-04 | D | A battery's grid charging bill falls as wind and solar age |
| e5-15 | D | The growth rate "ppa" has no effect on a PPA |
| e5-16 | D | Payback does not say that it counts from the financial close |
| e5-17 | D | Yearly payments are 0.27 % off in a leap year |
| e5-18 | D | Two unstated rules for investment lines typed in the business case |

Known before and not repeated: the 20-year write-off class of the switchgear, unmarked money years (#3066 and its follow-up), the interest rate used for sizing (#3116), battery cell life, end-of-study value, GBP read as EUR, the CO2 price of storage and ammonia.

## Inventory

Money is in the case's currency; cash is nominal unless the case is set to real; year 0 is the financial close.

| Figure | Unit | How it is worked out | Where | Recomputed by | Result |
|---|---|---|---|---|---|
| Investment, first build | EUR | size × unit cost × (1 + contingency), spread over the building years, not escalated | `services/finance/cashflow.py:161` | by hand, 9 templates | right |
| Investment, later stages | EUR | as above, grown to the year it is paid | same | by hand, 5 staged templates | right |
| Replacement | EUR | cost grown to the last year of service of the old part | `services/finance/replacements.py:110` | by hand | right |
| End value | EUR | share of life left, as an annuity at the sizing rate | `cashflow.py` | by hand | right |
| Yearly operating lines | EUR/yr | first-year amount × growth × ageing | `cashflow.py:161` | by hand, line by line | right; inputs wrong in e5-03, 06, 08, 20, 21 |
| Tax, Germany, Netherlands, US, Canada | EUR/yr | taxable income × rates, losses, interest limits, credits | `services/finance/tax.py:245` | by hand, with and without 60 % debt (Canada without) | right for the first build; e5-07 later |
| Debt service, fees, reserve, construction interest | EUR/yr | annuity, level, sculpted, share of uses | `services/finance/debt.py:221` | by hand, four structures | right |
| DSCR, LLCR, PLCR | – | cash for debt / debt service, present values | `services/finance/engine.py:119` | by hand | right |
| NPV, IRR | EUR, % | discounted from the close | `services/finance/metrics.py:50`, `70` | by hand and exact dates | right; e5-12 when both years coincide |
| Payback | years | first year the running equity cash turns positive | `engine.py:94` | by hand | right; e5-16 label |
| LCOE nominal, real | EUR/MWh | (value − equity value) / discounted energy | `engine.py:372` | by hand; SAM parity in the suite | e5-01, 02, 19 |
| LCOS | EUR/MWh | storage cost / discounted discharge | `services/finance/lcos.py:76` | by hand on the hybrid plant | right; e5-19 for the real one |
| Solved PPA price | EUR/MWh | price that gives the target equity return | `engine.py:575` | typed into the contract and solved again: 8.00 % | right |
| Party NPV | EUR | minus the owner's cash with that party | `services/finance/report.py:836` | closed form | right |
| Tariff bill: energy, volume steps, peaks, ratchet, net, capacity, fixed | EUR/yr | rates on the metered quarter hours | `services/commercial/tariff_engine.py:501` | plain loops over 2028 and 2030, both clock changes | right; e5-17 for capacity |
| PPA, CfD, lease, demand response, service contracts, first year | EUR/yr | price × quantity, or difference to a reference; negative prices suspend | `services/commercial/contracts.py:509` | formulas read; lease and shares by hand | right; e5-09, 10, 17 |
| Business case: lines, shares, refresh, working capital, P&L | EUR/yr | quantity × price, grown | `services/finance/business_case.py:586`, `1014` | by hand | right; e5-18 |
| Business case: break-even price | EUR/unit | price at which the NPV is 0 | `business_case.py:1433` | NPV summed again at that price: 0 | right |
| Sensitivity: capex, discount rate | EUR, % | change the input and solve again | `services/ic_sensitivity.py:332` | same inputs typed in, or cash discounted by hand | right |
| Sensitivity: opex, ageing | EUR, % | as above | same | hand case; four ageing rates | e5-05, e5-21 |
| Cost and cost per MWh by carrier | EUR, EUR/MWh | annual cost / output | `services/compare/economics.py:84` | by hand | e5-06, 11, 14 |
| Asset table | EUR, EUR/MWh | same per asset | `services/results/asset_economics.py:43` | by hand | e5-11 |
| Cost breakdown | EUR | cost by kind | `services/results/cost_breakdown.py:95` | against the solver's objective | e5-06 |
| Distance at which a grid line pays | km | cost gap / cost per km | `services/finance/grid_extension_breakeven.py:42` | closed form, read | right |

## Hand-offs

| From → to | Counted | Result |
|---|---|---|
| Solve → case, energy | 132 yearly entries of 8 templates, name by name | no difference |
| Solve → case, plant bought | 29 plants built, each with its price; 28 candidates not built, none priced | nothing missing, nothing extra |
| Solver's objective → cost lines | the microgrid, with and without start costs | whole objective explained; start costs differ (e5-06) |
| Engine → report → workbook → report chapter | every headline and every yearly line, 6 cases | equal |
| Case → results, source of each input | 14 marks | all lost (e5-13) |
| Contract → solve | share, stage | share lost (e5-10); start of the plant lost (e5-20) |
| Tariff → solve against bill | `services/commercial/gap.py` | read, not recomputed |

## Where the inputs come from

| Input | Value shipped | Source | Shown with the result? | Can be changed |
|---|---|---|---|---|
| Discount rate, cost of equity | 7 %, 9 % (hybrid plant) | assumed, in `finance_assumed` | no (e5-13) | finance inputs |
| Growth rates, inflation | 2 % | assumed | no (e5-13) | finance inputs |
| Study length, closing date, ageing, end value, write-off classes | per template | assumed | no (e5-13) | finance inputs |
| Tax rates | by year | law, cited in `services/finance/packs/` | rates and pack named | choice of pack, municipal rate |
| Municipal trade-tax rate | 400 % | assumed | no (e5-13) | finance inputs |
| Contingency, spread of investment, stage lead time | per template | no mark | no (e5-13) | finance inputs |
| Unit costs and lives | per asset | defaults pack, with source and year | yes, on the asset | asset form |
| Power prices | template series | "illustrative (assumed)" on the series | not checked | library, ENTSO-E prices |
| Contract prices | per template | assumed | not checked | contract form |
| Hydrogen bought instead, CO2 price | 2 EUR/kg, 0.010 t/kg; 80 to 120 EUR/t | "synthetic demo value" | not checked | commercial inputs |

## Tests left behind

`tests/test_engine_check_e5_reference.py`: a German project year by year, each party's NPV, and a leap and an ordinary year's bill by plain loops. Each fails when the matching engine line is changed. Open faults have no test in the suite; the test each needs is named in its finding.

## Not checked

- Screen figures by eye in the running app; only what the server sends was compared.
- The gap between bill and solve, and ENTSO-E price reading: read, and covered by the repo's own tests, not recomputed.
- Demand response, energy-as-a-service and retail contracts by whole-case numbers.
- Grants and production credits beyond the US and Canadian cases above.
- LCOS of the microgrids by hand.
- Business-case lines linked to solve results, and the built-in presets.
- Cases without any candidate, and years with a negative total output.
