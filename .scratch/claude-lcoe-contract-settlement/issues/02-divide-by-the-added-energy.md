<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 · E5-02: with a comparison site, divide by the energy the investment adds

Status: needs-triage; plan for the finance review, not built

Finding: `.scratch/engine-check-2026-12-22/issues/e5-02-*.md` on `claude/engine-check-e5-economics`. Owner decision BC-LCOE-1, as passed on by the coordinator: divide by the energy the investment adds, "not established" with the reason when it adds almost none; NPV and IRR unchanged. Closes `.scratch/finance-engine/02`.

## Plan

LCOE = PV(cost the investment adds) / PV(energy it adds), both at the cost of equity.

1. **Energy added** = the owner's generation with the investment, minus its generation on the comparison site, year by year, both degraded.
   - Comparison site solved again (`site_today`): its own dispatch gives the generation. The adapter puts it in the comparison template's `energy_mwh`, which is empty today.
   - Comparison without a solve: that site has none of the owner's assets, so 0.
2. **Cost added** = capex, replacements and tax less the end value, as today, plus the change in running cost, from two kinds of line:
   - The owner's own units (fixed O&M, running cost, fuel): the change with its sign. When the new unit replaces an old unit's output, both that energy and its fuel drop out, so numerator and denominator cover the same units.
   - The bill, bought energy, bought products and CO2: only an increase counts as a cost. A saving stays value, as today.
   - Skipped as today: the degradation pair and the settlement of a sale (ticket 01).
3. **Not established** when the added energy is 1 % or less of the owner's generation, or negative: `lcoe_not_established:investment_adds_almost_no_energy`. The same when the comparison generation is unknown. Text on every surface: "The investment adds almost no energy, so a cost per MWh says nothing. Use NPV and IRR."
4. **Real LCOE**: the same two series, with today's guard on the discounted energy.
5. **Lifecycle cost per MWh** divides an added cost by all energy too. It gets the same denominator and the same "not established".
6. `lcoe_inputs` keeps its form (`value`, `energy_mwh`), now with the added energy, so the rebuilt figure in the checked results still equals the headline.
7. The digest part `lcoe_rule` gets a new value and is then present for every case, because the rule moves for each case with a comparison site.

## Prototype, as shipped

| Template | LCOE today | Energy added, share of own (discounted) | LCOE by this plan |
|---|---|---|---|
| `eh_ipp_hybrid` | 87.67 (after 01) | 100 % | **87.77**, equal to the finding's own rebuild from the dispatch |
| `eh_h2_hub` | 11.32 | 15.8 % | **84.46** |
| `eh_datacenter` | 110.01 | 0.00 % | not established |
| `eh_datacenter_staged` | 74.08 | 0.00 % | not established |
| `eh_microgrid` | 18.71 | 0.77 % | not established (it is a battery; without the limit: -418) |

The other four templates follow with the build. NPV is unchanged in these five.

## Questions for the reviewer

1. Is 1 % the right limit? The microgrid sits at 0.77 %, so a limit below that would show -418 EUR/MWh.
2. Above the limit the added cost can still be negative, when an investment saves more at the old units than it costs. I suggest "not established" with its own reason, "the investment lowers the cost of the energy". Agreed?
3. An increase of the bill counts as a cost and a saving as value, per line and per year. The lifecycle cost does the same today. Agreed?

## Tests

Hand case with one old and one new unit: energy moved from the old to the new gives "not established"; energy added gives the hand figure. A shared fixed O&M line counts once. The hybrid's network charge counts. A comparison site with unknown generation gives a reason, never a number. NPV, IRR, tax and debt stay byte-equal.
