<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 · E5-02: with a comparison site, divide by the energy the investment adds

Status: ready-for-human; built; the owner decides BC-LCOE-2 (product equipment, one switch, below); partly done (#3146, #3248), checked 2026-12-30; left: Where the cost per MWh is 'not established', data centres and microgrids are not pointed to 'Cost per MWh served' as the finance review asked.

Finding: `.scratch/engine-check-2026-12-22/issues/e5-02-*.md` on `claude/engine-check-e5-economics`. Owner decision BC-LCOE-1 (2026-12-22; `docs/agents/owner-decisions.md` on the coordinator's branch, not on master yet):

> Which energy does the business case LCOE divide by when the site already has plant? Owner picked the energy the investment adds, "not established" when it adds almost none; NPV and IRR unchanged

 Closes `.scratch/finance-engine/02`.

## Plan

LCOE = PV(cost the investment adds) / PV(energy it adds), both at the cost of equity.

1. **Energy added** = the owner's generation with the investment, minus its generation on the comparison site, year by year, both degraded.
   - Comparison site solved again (`site_today`): its own dispatch gives the generation. The adapter puts it in the comparison template's `energy_mwh`, which is empty today.
   - Comparison without a solve: that site has none of the owner's assets, so 0.
2. **Cost added** = capex, replacements and tax less the end value, as today, plus the change in running cost, from two kinds of line:
   - The owner's own units (fixed O&M, running cost, fuel): the change with its sign. When the new unit replaces an old unit's output, both that energy and its fuel drop out, so numerator and denominator cover the same units.
   - The bill, bought energy, bought products and CO2: only an increase counts as a cost. A saving stays value, as today.
   - Skipped as today: the degradation pair and the settlement of a sale (ticket 01).
3. **Not established** when the added energy is 5 % or less of the owner's generation, or negative: `lcoe_not_established:investment_adds_almost_no_energy`. The same when the comparison generation is unknown. Text on every surface: "The investment adds almost no energy, so a cost per MWh says nothing. Use NPV and IRR."
4. **Real LCOE**: the same two series, with today's guard on the discounted energy.
5. **Lifecycle cost per MWh** divides an added cost by all energy too. It gets the same denominator and the same "not established".
6. `lcoe_inputs` keeps its form (`value`, `energy_mwh`), now with the added energy, so the rebuilt figure in the checked results still equals the headline.
7. The rule `lcoe` in the digest part `case_rules` goes up by one and is then present for every case with a comparison site, because the rule moves for each case with a comparison site.

## First prototype (superseded by "As built" at the end)

| Template | LCOE today | Energy added, share of own (discounted) | LCOE by this plan |
|---|---|---|---|
| `eh_ipp_hybrid` | 87.67 (after 01) | 100 % | **87.77**, equal to the finding's own rebuild from the dispatch |
| `eh_h2_hub` | 11.32 | 15.8 % | **84.46** |
| `eh_h2_hub_staged` | 8.82 | 9.5 % | **171.32** |
| `eh_ammonia_staged` | 7.74 | 17.7 % | not established: the added cost is negative (-28.82) |
| `eh_concentrator_staged` | 0.69 | 1.06 % | not established (without the limit: 77.33) |
| `eh_datacenter` | 110.01 | 0.00 % | not established |
| `eh_datacenter_staged` | 74.08 | 0.00 % | not established |
| `eh_microgrid` | 18.71 | 0.77 % | not established (it buys a battery; without the limit: -418) |
| `eh_microgrid_staged` | 56.16 | 1.73 % | not established (without the limit: -2,141) |

NPV is unchanged in all nine.

## Questions for the reviewer

1. Is 5 % the right limit? The nine templates fall in two groups: 0 to 1.7 %, and 9.5 % or more. Any limit between 2 and 9 % gives the same table.
2. Above the limit the added cost can still be negative, when the investment saves more at the old units than it costs (`eh_ammonia_staged`). I suggest "not established" with its own reason: "The investment lowers the site's own generation cost by more than it costs." Agreed?
3. An increase of the bill counts as a cost and a saving as value, per line and per year. The lifecycle cost does the same today. Agreed?

4. The cost of equipment that generates nothing (battery, electrolyser, fuel cell) is in the added cost, and the denominator counts generators only, both as today. The hybrid's 87.77 includes its battery. For the hydrogen hub it means that the electrolyser's cost lands on the electricity. Keep it, or leave out a unit that makes another product?

## Finance ruling: GO with conditions (reads before the questions above)

1. The limit is 5 % of the discounted energy, but as a share of ALL own generation it would also refuse a sound small wind farm at a large owner. See the table below.
2. Negative added cost: "not established" with that reason. It applies to `eh_ammonia_staged`.
3. Not per line: net each group first (the electricity bill with bought energy and network; bought products; CO2), then count an increase. Test: splitting a bill line changes nothing.
4. The electrolyser is the owner's choice. Its cost stays in, with its tax and end value. Recommended: "not established" when the investment includes product equipment, so 84.46 and 171.32 go.
5. Data centres and microgrids point to "Cost per MWh served" (#3060) under its own name, never as the LCOE.

### Added energy against the new generators' own output (discounted MWh)

A new generator is one that is not built on the comparison site; here, one that generates nothing there.

| Template | Added | New generators' output | Share of all own | Share of new |
|---|---|---|---|---|
| `eh_ipp_hybrid` | 1,979,611 | 1,979,611 | 100 % | 100 % |
| `eh_concentrator_staged` | 967,739 | 967,739 | 1.06 % (wrong, see below) | 100 % |
| `eh_h2_hub_staged` | 502,262 | 667,769 | 9.5 % | 75.2 % |
| `eh_h2_hub` | 929,005 | 1,899,365 | 15.8 % | 48.9 % |
| `eh_microgrid_staged` | 11,769 | 372,463 | 1.7 % | 3.2 % |
| `eh_datacenter` | 0 | 286,025 | 0 % | 0 % |
| `eh_datacenter_staged` | 0 | 4,698 | 0 % | 0 % |
| `eh_microgrid` | 3,955 | 0 | 0.8 % | none |
| `eh_ammonia_staged` | 1,205,350 | 0 | 17.7 % | none |

Suggested rule: at most 5 % of the new generators' output; where no new generator runs, at most 5 % of all own generation.

### The concentrator counts ore as energy

Its generator `mine` feeds a bus counted in tonnes, and today's LCOE divides by those tonnes: 0.69 "EUR/MWh". Without them its own generation is the new PV alone, and the added share is 100 %, so by this plan it shows 77.33. A generator on a tonne bus must leave the energy in any case.

## Tests

Hand case with one old and one new unit: energy moved from the old to the new gives "not established"; energy added gives the hand figure. A shared fixed O&M line counts once. The hybrid's network charge counts. A comparison site with unknown generation gives a reason, never a number. NPV, IRR, tax and debt stay byte-equal.

## As built

The code is `services/finance/added_energy.py`; the finance conditions above and the later ones are in it:

- The limit is 5 % of the new capacity's own output; where no new capacity runs, 5 % of all own output. "New" is capacity the comparison site lacks, never a unit that stands idle there.
- Only electricity counts, on `site_peak.electric_bus` plus the unit of the bus: no heat, steam, hydrogen, ammonia, ore, product buy-in, shortfall or load shedding. Fuel cells and CHP Links count through `site_link_generation`.
- The bill with bought energy and network, the bought products and the CO2 are each netted before an increase counts.
- The O&M and fuel of a unit that makes no electricity (a boiler, an electrolyser) count only where they rise: their saving is value. The supply of a fuel that an owned Link turns into electricity stays with the electricity.
- A carrier or bus unit the app does not know gives no figure, also at the output of a Link.
- Differs from plan 5: with a comparison site the lifecycle cost has no figure per MWh. Its total leaves savings out line by line, so no energy covers the same units (a hand case gave 575 where the LCOE gave 254). No screen or report reads that figure; the total is unchanged.
- A reason stands in one sentence on the screen, on the headline card and in the workbook, the report and the chat. An unknown generation names its unit.

- BC-LCOE-2, open with the owner: product equipment (an electrolyser, a tank) that has a cost in the case, or uses more energy than on the comparison site, gives "not established: the investment makes another product". The switch is `added_energy.PRODUCT_RULE`, on as recommended.
- The same rule holds without a comparison site (finance ruling on #3146): the hydrogen hub built without one showed 12.23. There every piece of product equipment that runs or has a cost counts. The lifecycle cost per MWh follows. The 5 % limit stays for cases with a comparison site only.
- Also with the owner: equipment whose product all returns as electricity (electrolyser, tank and fuel cell, no hydrogen customer) is storage, not product equipment, so the LCOE is shown (`finance_case._all_returns`). Product leaves by a demand, by a Generator that can run negative (a sale), or by a store that ends fuller than it began. None of the nine templates has such a chain.
- A size of at most 0.001 MW (MWh for a store) is a solver's residue: not built, so neither new capacity nor product equipment.

Before (after ticket 01) and after, nominal EUR/MWh, on the nine shipped templates. NPV and IRR are equal in all of them:

| Template | Before | After | With the product rule off |
|---|---|---|---|
| `eh_ipp_hybrid` | 87.67 | 87.77 | same |
| `eh_h2_hub` | 11.32 | not established: makes hydrogen (its electrolyser replaces bought hydrogen) | 84.46 |
| `eh_h2_hub_staged` | 8.82 | not established | not established: the fuel cell runs on bought and own hydrogen on the comparison site |
| `eh_ammonia_staged` | 7.74 | not established: makes ammonia | 57.65 |
| `eh_concentrator_staged` | 0.69 | 77.33 (it buys only PV and a battery) | same |
| `eh_datacenter` | 110.01 | not established: adds no electricity | same |
| `eh_datacenter_staged` | 74.08 | not established: adds no electricity | same |
| `eh_microgrid` | 18.71 | not established: adds almost none | same |
| `eh_microgrid_staged` | 56.16 | not established: adds almost none | same |

Solved again on master bd213267, with the sizing at the real rate (#3116): hybrid 94.36 to 94.59, staged concentrator 0.82 to 82.53, hydrogen hub 12.33 before and 85.27 with the product rule off, staged ammonia 8.35 and 59.48; the other five are not established for the same reasons. NPV and IRR are equal in all nine.

The hydrogen hub's figure may move again: E1-14 looks at its fuel cell (a 10 MW start size with a price).

### Ammonia: from -28.82 in the first prototype to 57.65

The first prototype counted the saved ammonia purchase with its sign, as a lower running cost of the owner's own units. As built it is value: bought products are a group of their own. Netting is not the cause. Present values at 7 %, 19 years, MEUR:

| Line | With the investment | Comparison site | First prototype | As built |
|---|---|---|---|---|
| First capex | 1.449 | 0 | 1.449 | 1.449 |
| Capex of the later stages | 42.758 | 0 | 42.758 | 42.758 |
| Tax | 20.610 | 0 | 20.610 | 20.610 |
| End value | -11.967 | 0 | -11.967 | -11.967 |
| Fixed O&M, new electrolysers | 16.447 | 0 | 16.447 | 16.447 |
| Fixed O&M, hydrogen and ammonia tanks | 0.196 | 0 | 0.196 | 0.196 |
| Bought electricity | 5.495 | 10.546 | 0 (saving) | 0 (saving) |
| Network charge | 1.339 | 2.590 | 0 (saving) | 0 (saving) |
| Bought ammonia | 43.208 | 147.435 | -104.226 | 0 (saving) |
| **Added cost** | | | **-34.733** | **69.494** |

Added electricity, discounted MWh, the same in both: solar park 2,883,346 - 1,603,876 = 1,279,470; wind farm 3,940,551 - 4,014,671 = -74,120; total 1,205,350. The case buys no generator, so the added electricity is solar power that was curtailed before.
