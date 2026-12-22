<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-19 · A · The real LCOE is in the closing year's money but is labelled with the study year's

Status: needs-triage

**Wrong.** The real LCOE takes inflation out back to the first year of the case, the financial close (`services/finance/engine.py:398`, exponent 0 at the close). Its label names the base year: the results headline says "investment case · real basis, 2030 EUR" and sends `money_year` 2030 (`services/results/headline_kpis.py:309`). Every year between close and base year makes the figure one year's inflation too low.

| Case | Close | Labelled | Shown, EUR/MWh | Right, EUR/MWh |
|---|---|---|---|---|
| `eh_ipp_hybrid` | 2028 | 2030 | 74.70 | 77.71 |
| `eh_datacenter` | 2029 | 2030 | 95.92 | 97.84 |
| `eh_microgrid` | 2029 | 2030 | 16.32 | 16.65 |

**Routes.** (1) By hand (`e5-scripts/realyear.py`): the constant price in year-X money which, raised by inflation each year, has the same present value as the nominal LCOE. X = closing year gives the engine's figure to the last digit; X = 2030 gives the right column. (2) A 2028 price in 2030 money: 74.695 × 1.02² = 77.713.

The storage cost (real LCOS) uses the same rule (`services/finance/lcos.py:97`), so it is also in closing-year money: IPP 128.07, in 2030 money 133.25. The checked-answers calculation repeats the engine's formula (`harness/investment_calculations.py:267`), so it agrees with the engine and cannot catch this.

The nominal LCOE is not affected. These figures also carry e5-01 and e5-02.

**Fix, for the builder.** Multiply the real LCOE and LCOS by (1 + inflation) ^ (base year − closing year), in the engine and in the checked calculation. Then label and figure agree with the rest of the case, whose costs are in base-year money.
