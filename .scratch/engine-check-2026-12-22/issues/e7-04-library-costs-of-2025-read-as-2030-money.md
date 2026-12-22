<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7-04 (A): the investment case spends 2025 equipment prices as if they were 2030 prices

Status: needs-triage
Area: E7 chain, library to investment case

The power producer template's wind, solar and battery costs come from the defaults library, and each cost's own record says "money of 2025". The case states prices in 2030 EUR and takes the same numbers as 2030 money. Nothing converts them and nothing says so. The app does know the rule: it refuses grid equipment priced in 2025 for the same case (`campus_assets_money_year_mismatch`).

| Power producer, as shipped and solved | Shown | 2025 costs carried to 2030 at the case's own 2 % a year |
|---|---|---|
| First investment | 128 353 281 EUR | 141 712 394 EUR |
| Project IRR before tax | 9.58 % | **8.54 %** |
| Project IRR after tax | 7.99 % | **7.14 %** |
| NPV after tax, at 7 % | 12.89 m EUR | **1.91 m EUR** |
| PPA price for the 8 % target | 65.30 EUR/MWh | **86.87 EUR/MWh** |

**Checked outside the engine.** From the exported cash flow lines, by hand: 9.5814 % and 12 888 499 EUR as shown; 8.5412 % before tax with the first investment carried to 2030. The after-tax and PPA figures of the right column are the engine's own, with the contingency raised to give that investment.

The right column is a lower bound of the gap: battery replacements and fixed O&M are from the same 2025 library and are not carried over in it. The 2 % is the case's own price growth; another index gives another figure.

**Who sees it.** Investment case, its export, the report, the business case, the PPA price solver. The cost's chip says "money of 2025" on the asset; the case does not.

**Reproduce.** New project from `eh_ipp_hybrid`, set the site, solve, run the investment case.

**Line.** `services/finance/case.py:600`: "Typed costs are real prices in base-year money, whatever `inputs.currency_year` states". `n.meta["asset_params"][…]["currency_year"]` is never read by the case.

**Fix.** Carry each cost from its recorded money year to the case's base year with the capex price growth, and show it; where the record has no year, say so. Or refuse, as for grid equipment. Test: the table's IRR, by hand from the cash flow lines.

**Related, not the same.** finance-engine 01 (base year 2025, close 2029: the first investment is not escalated). There the record and the base year agree. Both fixes touch the same line, so one owner should take them.
