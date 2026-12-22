

## Plan (for the finance reviewer, 22 December)

**Rule.** A contract line that contains the market price has two parts. The contract's part grows at the contract's indexation; the market's part grows at the `export` rate, like the plant's own market sales. `cashflow._two_legs` already does this for financial contracts and contracts for difference. Nothing new in the engine's arithmetic.

| Contract | Contract part | Market part |
|---|---|---|
| Baseload | indexed price × MWh | the rest: −market price × MWh |
| Market plus premium, no floor or cap | indexed premium × MWh | the rest: market price × MWh |
| Market plus premium with a floor or a cap | see choice below | |
| Fixed price; sleeving fee | unchanged, one part | none |

**Changes.**

1. `finance_case.py`: `_is_difference_contract` and `_difference_price` also take baseload. The line gets its price and volume as a financial contract does. Side effect: the PPA price solver then works for a baseload contract the owner sells (today: `solve_ppa_price_unknown`). The amount is linear in the price, so this is right.
2. `case.py`: a new optional `TemplateLine.reference_leg` for market plus premium. The line keeps no `price`, so the price solver goes on refusing it: a solved premium would otherwise be shown as a PPA price. `price_leg` is then the amount less the reference leg.
3. The places that copy or scale a line keep the new field in step: `_scaled`, the currency conversion (`finance_case.py:2076`), `business_case._ic_scaled`.
4. An unknown volume, or a line split between parties, stays one part and is flagged `difference_line_single_class`, as today.

**Floor or cap.** The hourly price is `min(cap, max(floor, market + premium))`. Its yearly sum is not a growth rate times this year's sum: the bound applies in more or fewer hours as the market grows. The case holds yearly sums only.

- Proposed: with a floor or cap, and a growth rate other than 0 for the market or the premium, the line is not established. Reason `ppa_bounds_not_projected:<contract>`, in words: "The floor or cap applies hour by hour. The case cannot yet carry it to later years when prices grow." With both rates 0 the figure is exact and stays.
- Alternative: carry the hourly market prices and volumes to the case and settle each year again. Exact, but the case then holds 8 760 values per contract. I would file this as the next step.

**Stored cases.** A stored report is out of date when its key (`investment_case_runner.assumptions_digest`) changes. The key holds the inputs only, so a corrected rule alone would leave old reports reading as current. One mechanism for all my contract fixes and E5-12: a new part `case_rules`, a list of the corrected rules that apply to this case, written only when at least one applies.

| Rule | Applies when |
|---|---|
| `contract_market_leg` (E5-08) | the owner is party to a baseload or market-plus-premium contract |
| `contract_paid_twice` (E5-09) | the site sells on a physical contract and its export earns a price |
| `contract_first_year` (E5-20) | a contract with a length, in a case with several stages |
| `investment_year` (E5-12) | the close is in the start year, or the lead time is 0 |

A case that no rule touches keeps its key, as with `degradation` and `energization` today. The case's own hash also stays: the new line field is left out of it when empty, as `price_qty_mwh` is.

**Shown.** "Revenue by stream" already puts the two parts in "PPA" and "market". For a baseload contract the market row then falls by the reference leg. For market plus premium the PPA row holds the premium only: is that the wish, or should the market part stay under PPA? Proposed: keep it under PPA, since the buyer pays it.

**Tests, red first.**

1. Baseload and market plus premium: each year's amount by hand, with the market at 2 %, the contract at 0 % and at 1 %.
2. The table above, both NPVs to the euro.
3. A baseload contract and a financial contract with the same flat volume and price give the same cash in every year.
4. Market growth equal to the contract's indexation: figures as before the change.
5. Floor or cap with growth: not established, with the reason; without growth: as today.
6. The price solver: baseload reaches the target return; market plus premium still refuses.
7. The report's key: changed for the two contract types, so a stored report reads out of date; unchanged for the nine templates.
8. Sizing (6)'s `sale` mark stays on the line, and its LCOE test stays green.

**Shipped templates.** None has either contract, so all nine keep their figures. Measured before the merge.

## Finance ruling (22 December), over the plan where they differ

1. Floor and cap: build the exact form now, one amount per operating year, worked out hour by hour when the case is built (as `_price_co2`). Check: a wind contract, floor 50, cap 90, year 10: 11.92 m exact, 13.17 m if the whole line grows. The floor and cap are not indexed; say so.
2. The market part of a premium contract stays under PPA; the row's label changes.
3. `case_rules` is {rule: version}, shared with Sizing (6) (#3135). Mine: `contract_market_part`.
4. Correction: "nothing new in the arithmetic" was wrong for staged cases. The market part grows from the template's year, export sales from the base year; with a second template in 2035 the line is −7.65 m and should be −8.45 m. Fixed for financial contracts and contracts for difference too, and they join the rule's condition.
