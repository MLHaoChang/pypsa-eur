<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 · E5-19: the real LCOE and LCOS in the money year of their label

Status: needs-triage; plan for the finance review, not built. No merge before the owner has chosen.

The owner chooses between: (1, recommended) show the figure in base-year money, as this plan does; (2) keep the figure and name the closing year in every label. The engine follows SAM's convention, so the figure itself is not a slip; its label is wrong.

Finding: `.scratch/engine-check-2026-12-22/issues/e5-19-real-lcoe-in-closing-year-money.md` on `claude/engine-check-e5-economics`.

## Cause

SAM's convention: inflation is taken out from the first year of the case, the financial close (`engine.py`, exponent 0 at `Timeline.y0`). So the constant price is in that year's money. Every label names the base year (`report.money_year`; no year at all when the currency year is not stated). The costs are in base-year money too.

## Plan

1. The real LCOE and the real LCOS are multiplied by (1 + inflation) ^ (base year - closing year). One helper in `services/finance`, used by both. A real-basis case (`price_basis: real`) has no factor: its cash is constant money already.
2. The nominal LCOE and LCOS, NPV and IRR do not change.
3. The checked answer has its own reference. It finds the constant base-year price p with PV of p x (1 + inflation) ^ (year - base year) x energy = the numerator, summed year by year. It does not call the engine's helper and does not use its real rate. It needs the base year in the retained inputs (`lcoe_inputs.base_year`). A report stored without it reads "inputs not retained".
4. The SAM pins stay exact: SAM states its real LCOE in the closing year's money. The test multiplies SAM's own figure by the same power, written out in the test, and keeps the 1e-10 tolerance.
5. the rule `lcoe` in the digest part `case_rules` goes up by one and is then present for every nominal case with an inflation rate, because each of those figures moves when the closing year is not the base year.

## Expected, from the finding

| Case | Real LCOE today | After 04 alone |
|---|---|---|
| `eh_ipp_hybrid` | 74.70 (71.77 after 01) | 77.71 (74.67 after 01) |
| `eh_datacenter` | 95.92 | 97.84 |
| `eh_microgrid` | 16.32 | 16.65 |

Real LCOS of the hybrid plant: 128.07 today, 133.25 after.

## Tests

By hand: closing year 2028, base year 2030, 2 % inflation gives the factor 1.02 squared. Closing year = base year gives factor 1. The price raised by inflation each year from the base year has the same present value as the nominal LCOE. Mutants: exponent sign, factor on the nominal figure, factor on a real-basis case.
