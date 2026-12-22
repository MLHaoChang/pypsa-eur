<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-01 · A · The financial LCOE counts a losing PPA settlement as a cost of the plant

Status: needs-triage

**Wrong.** For the wind, solar and battery plant (`eh_ipp_hybrid`, as shipped) the investment case shows a nominal LCOE of **91.24 EUR/MWh**. The plant's own costs give **87.77 EUR/MWh**. The gap is the yearly loss on the wind PPA's difference payment, which is less revenue, not a cost of making power. A contract that gains is not counted the other way.

**Line.** `services/finance/engine.py` `_asset_costs` (lines 452-467) adds the negative part of *every* line without a counterpart in the comparison site, contract settlements included. `value` (line 381) then exceeds the operating revenue. The docstring says "net + these = the operating revenue exactly"; with a settlement line below zero it does not.

**Two routes.**

1. Costs only, from the dispatch and typed inputs: PV(capex + replacements + O&M + bought energy + network charges + tax - end value) / PV(degraded generation), at 9 %: 87.77. (`e5-scripts/rebuild_ipp.py`, no engine function called; the same script reproduces capex, replacements and end value to the cent.)
2. The same cash written in three ways, through the engine (`e5-scripts/lcoe2.py`; tenor removed so the lines can be merged). Every year's equity cash is identical to 5e-9 EUR and the NPV and IRR are equal, but the LCOE is not:

| How the PPA is written | NPV, EUR | LCOE, EUR/MWh |
|---|---|---|
| financial settlement, one difference line | 442 850.83 | 95.68 |
| physical delivery at the PPA price | 442 850.83 | 86.22 |
| price leg and market leg as two lines | 442 850.83 | 137.49 |

As shipped, moving only the wind PPA price from 45 to 75 to 100 EUR/MWh gives an LCOE of 96.1, 89.3 and 90.7.

**Who sees it.** The headline LCOE (nominal and real) in the investment case, the report chapter, the workbook and the chat, for any case with a financially settled PPA or CfD.

**Fix, for the builder.** Leave the settlement of a sale (`ppa_settlement`, `cfd_settlement` on the owner's own output) out of `_asset_costs`. A contract the owner buys under (lease, energy service fee) stays a cost. Test: the three rows above give one LCOE. Results stored before the fix must read out of date.

**Test.** `e5-scripts/lcoe2.py`; kept out of the suite while the fault is open.
