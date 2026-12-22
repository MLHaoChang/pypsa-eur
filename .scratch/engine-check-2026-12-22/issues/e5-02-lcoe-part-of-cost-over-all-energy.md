<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-02 · A · With a comparison site, the LCOE divides part of the cost by all of the energy

Status: needs-triage

**Wrong.** In the data centre and microgrid templates the LCOE is lower than the fuel of the energy it covers.

| Template, as shipped | LCOE shown (nominal) | Fuel alone, same energy and discounting | All costs of that energy, before tax | Same, with the case's tax |
|---|---|---|---|---|
| `eh_datacenter` | **110.01** | 160.88 | 192.78 | 188.49 |
| `eh_microgrid` | **18.71** | 55.01 | 71.13 | 73.83 |

EUR/MWh, at the 7 % cost of equity, 15 years. The real figures (95.92 and 16.32) are built from the same numerator.

**Why.** The denominator is the generation of every asset the owner has, old and new. The numerator nets every cost line that also exists on the comparison site: `_asset_costs` (`engine.py:452-467`) skips a shared key. So the fuel of `genset_3`, `genset_4`, `diesel_1`, `diesel_2` and `diesel_3` drops out as a saving, while their MWh stay.

**Two routes.**

1. Lower bound by hand. Data centre, year 1, from the dispatch: 61 310 MWh of gas generation at 165 EUR/MWh over 70 998 MWh of own generation is 142.5 EUR/MWh in year-1 money before any investment. An LCOE of 110 cannot cover it.
2. Full cost from the dispatch, marginal costs and investment (`e5-scripts/lcoe3.py`): the last two columns.

The flag `lcoe_on_incremental_value` says "The LCOE is computed on the incremental cash against the comparison site". It does not say that the energy is not incremental.

**Related.** `.scratch/finance-engine/02` (open) reports the fixed O&M part of the same line and asks whether the identity is intended. This is the effect on the shown figure, and it is mostly fuel. Taking the comparison site away is not the fix by itself: the data centre then shows 591.5, because the grid purchases of the whole site are divided by its own generation only.

**Owner's choice.** What should the LCOE mean when there is a comparison site?

1. (Recommended) All costs of the owner's generation over all of its MWh, without grid purchases: 188.5 and 73.8. The comparison site then plays no part in the LCOE.
2. The new investment only: its own costs over its own MWh. Not established when it makes no energy, as with a battery.
3. No LCOE when there is a comparison site; show NPV and IRR.

**Decided: BC-LCOE-1 (22 December).** The LCOE divides by the energy the investment adds; "not established" when it adds almost none. That is option 2.

What the two templates show under it (`e5-scripts/added.py`, year 1):

| Template | New plant | Owner's own generation, today → with it | LCOE under BC-LCOE-1 |
|---|---|---|---|
| `eh_datacenter` | gas unit, 31 404 MWh | 70 998 → 70 998 MWh | **not established**: nothing is added |
| `eh_microgrid` | battery, no generation | between 55 616 and 57 026 → 57 026 MWh | **not established**: 1 410 MWh at most, all of it battery losses |

In the microgrid 4 237 MWh of diesel give way to sun and wind that was thrown away before. The load stays 55 347 MWh, so the owner's generation can only grow by the battery losses: 1 410 MWh for the old and new battery together. Today's sun and wind output is not kept in the case, hence the range.

Does the data centre's gas unit count as added? Its plant is new, its energy is not: the same 31 404 MWh came from `genset_4` before. If the decision means the new unit's own output instead, the figure is 247.76 EUR/MWh with the case's tax (257.42 before tax), of which 185.58 is fuel. That says what the new unit costs, not what the investment saves. Recommended: keep "not established", and let NPV and IRR speak.

**Test.** An LCOE is never below the discounted fuel of its own MWh; changing the comparison site alone leaves option 1's figure as it is.
