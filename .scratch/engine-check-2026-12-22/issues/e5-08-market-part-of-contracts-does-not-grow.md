<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-08 · A · The market part of a baseload or market-plus-premium contract does not grow with the market

Status: needs-triage

**Wrong.** A baseload contract pays (contract price − market price) × MW. A market-plus-premium contract pays market price + premium. In both, the market price is part of the line. The case grows the whole line at the contract's own indexation, which is 0 % unless the user types one, while the plant's direct market sales grow at the `export` rate (`services/results/finance_case.py:395-430`, `_is_difference_contract` and `_difference_price`). Financial pay-as-produced contracts and contracts for difference are right: they are split into two parts.

`eh_ipp_hybrid` with its two contracts changed, market growth 2 %, discount rate 7 %:

| Contract | NPV shown, EUR | IRR shown | Right NPV, EUR | Right IRR |
|---|---|---|---|---|
| baseload, 10 MW each (65 and 50 EUR/MWh) | **+2 939 658** | 7.22 % | **−2 513 489** | 6.81 % |
| market plus premium (premium 0) | 66 493 908 | 12.67 % | 70 452 899 | 13.01 % |

With the baseload contract the verdict turns over. The second row also holds the double payment of E5-09; the difference between its columns is this fault alone.

**Routes.** (1) By hand: the market part × (1.02^k − 1) for each contract year, after tax, discounted. (2) The same case with the line marked as two parts, run through the engine. Both give the same euro (`e5-scripts/ppa_growth.py`).

**Fix, for the builder.** Treat both forms as two-part lines. Market plus premium with a floor or a cap is not linear in the market price: apply the floor and cap year by year, or refuse a growth rate other than the contract's.
