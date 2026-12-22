<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Before and after, measured 2026-12-22

The app's own runs (template created, solved, investment case; then a grid study and the case again) on the base `8b8ba0cf` and on
this branch at `928b805c`; the hybrid plant measured again at `b99b4602`, with equal figures. NPV and IRR after tax, EUR. Capex is the
purchase cost before the case's 5 % contingency (with it, the plant without grid study goes from 128.35 m to 141.71 m).

## Renewables IPP (`eh_ipp_hybrid`), no grid study

| | capex | project NPV | project IRR | equity NPV | LCOE nominal, EUR/MWh |
|---|---|---|---|---|---|
| today | 122.24 m | 12.89 m | 7.99 % | -11.19 m | 91.24 |
| purchase costs converted | 134.96 m | 0.30 m | 7.02 % | -23.69 m | 97.55 |
| and upkeep (this PR) | 134.96 m | -1.26 m | 6.91 % | -24.96 m | 98.20 |

The base run gives the same figures as "today" (12,888,498.92).

The chain check (E7-04, `claude/engine-check-e7-chain`) measured the same fault on its own and gives 1.91 m. It carries only the first
investment to 2030 money. Its case, run through the same engine and then widened, reaches this table:

| Carried from 2025 to 2030 money | project NPV | project IRR | before tax | PPA price for 8 % |
|---|---|---|---|---|
| nothing (today) | 12.89 m | 7.99 % | 9.58 % | 65.30 EUR/MWh |
| first investment (E7-04) | 1.91 m | 7.14 % | 8.54 % | 86.87 EUR/MWh |
| and battery replacements (83.48 → 92.16 m) and end value (63.63 → 70.25 m) | 0.30 m | 7.02 % | 8.41 % | 89.83 EUR/MWh |
| and fixed upkeep (this PR) | -1.26 m | 6.91 % | 8.28 % | 92.58 EUR/MWh |

## The same plant after a grid study (EUR 2.75 m of switchgear in 2025 money)

Today the case is refused (`campus_assets_money_year_mismatch`) and gives no figure. The first row is what it would give with the
costs read as they are.

| | capex | project NPV | project IRR | equity NPV | LCOE nominal, EUR/MWh |
|---|---|---|---|---|---|
| costs as they are (no figure today) | 124.99 m | 10.31 m | 7.77 % | -13.81 m | 92.56 |
| purchase costs converted | 138.00 m | -2.51 m | 6.83 % | -26.55 m | 99.00 |
| and upkeep (this PR) | 138.00 m | -4.11 m | 6.71 % | -27.86 m | 99.66 |

The after-tax figures need a tax class for the switchgear, which the user picks; the test used 20 years straight-line. Without it the
after-tax NPV is "not established", before and after this PR. One cable stays unresolved in this study: no library cable fits it.

## The other eight templates

Every field of the stored report is equal on both versions, the staleness key included.

| template | project NPV, before = after |
|---|---|
| eh_datacenter | -17,784,674.58 |
| eh_h2_hub | -1,837,032.51 |
| eh_microgrid | 1,653,691.12 |
| eh_ammonia_staged | 40,952,256.54 |
| eh_concentrator_staged | 41,525,668.19 |
| eh_datacenter_staged | -6,538,421.82 |
| eh_h2_hub_staged | -7,278,710.58 |
| eh_microgrid_staged | 25,200,745.85 |
