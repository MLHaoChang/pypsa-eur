<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Before and after, measured 2026-12-28

"Before" is `claude/batch-1222-97` at `5d504fc2`, which holds the contract fixes up to #3195; "after" is this branch with that batch
merged in (`75b156a9`). The hybrid plant's figures are the ones the owner accepted on 2026-12-25 (HYBRID-FIGURES-1), unchanged.
These replace the figures of 2026-12-22: the sizing now counts the wear of the battery cells and buys no battery for the hybrid
plant, and the first investment is paid in the money of the year it falls in. NPV and IRR after tax, EUR. Capex is the purchase cost
in 2030 money, before the case's contingency.

## Renewables IPP (`eh_ipp_hybrid`), no grid study

| | capex | project NPV | project IRR | equity NPV | LCOE nominal, EUR/MWh | PPA price for 8 % |
|---|---|---|---|---|---|---|
| before | 103.10 m | 31.08 m | 9.75 % | 7.15 m | 66.96 | 29.54 |
| purchase costs converted | 113.83 m | 22.57 m | 8.84 % | -1.66 m | 71.46 | |
| and upkeep (this PR) | 113.83 m | 21.03 m | 8.72 % | -2.91 m | 72.11 | 49.21 |

Checked by a separate calculation from the unconverted case (each cost and its upkeep x 1.02^5, tax and end value included):
project NPV 22,567,455.44 and 21,027,803.82, equity NPV -2,911,382.77; equal to the app to the cent.

## The same plant after a grid study (EUR 1.72 m of switchgear in 2025 money)

Before this PR the case is refused (`campus_assets_money_year_mismatch`) and gives no figure. The first row is what it would give with
the costs read as they are.

| | capex | project NPV | project IRR | equity NPV | LCOE nominal, EUR/MWh |
|---|---|---|---|---|---|
| costs as they are (no figure before) | 104.82 m | 29.51 m | 9.57 % | 5.55 m | 67.78 |
| purchase costs converted | 115.73 m | 20.86 m | 8.68 % | -3.40 m | 72.36 |
| and upkeep (this PR) | 115.73 m | 19.29 m | 8.56 % | -4.68 m | 73.01 |

**One figure rests on an assumption:** the after-tax figures need a tax class for the switchgear, which the user picks. This table
takes 20 years, straight line. Without a class the after-tax NPV is "not established" (measured again on 2026-12-28).

## The other eight templates

Every figure compared (NPV before and after tax, IRR, equity NPV, capex) is the same number on both versions; nothing is converted.

| template | project NPV, before = after |
|---|---|
| eh_datacenter | -18,227,160.00 |
| eh_h2_hub | -1,065,791.62 |
| eh_microgrid | 2,443,856.34 |
| eh_ammonia_staged | 36,076,582.66 |
| eh_concentrator_staged | 43,068,841.09 |
| eh_datacenter_staged | -6,654,993.75 |
| eh_h2_hub_staged | -9,964,338.10 |
| eh_microgrid_staged | 27,422,713.50 |

The two data centres and the staged microgrid moved since 2026-12-24 through other PRs (#3357, the gas engine's price; #3261, what the
island plan must hold), not through this one.
