<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06 P5: units on offer

Status: needs-info; waits for 01, 02
Size: M
Review: GK A2, finance gatekeeper
Blocked by: 01, 02 (G4), sourced failure data

**Goal:** A list of units per site: size, cost per purchase year, failure data, common-cause group, fade, each with a source the user can change.

**Files:** `services/integrated_design/candidates.py` (new), defaults pack, campus library, `services/adequacy/bop.py`.

## Conditions

1. Costs per purchase year from technology-data v0.14.0, the pack's own source (`../cost-path.md`). A user's cost is never overwritten.
2. 2027 is interpolated and marked. Transformers, cables and switchgear: factors in `../cost-path.md`, marked assumed. UPS has no path and is marked.
3. One money year for everything, by the conversion of issue 29 (owner, 22 December: 2 % a year, marked assumed).
4. Batteries get an investment cost, calculated with interest and lifetime named.
5. Whole units only: five electrolysers of 15 MW are not one of 75.
6. Feeders, transformers and grid connections are units. A cable's failure rate is per km plus two terminations.
7. **Transformers above 40 MVA:** prices with row codes in `../cost-path.md`. A new pack version adds 33/11 kV at 63 and 80 MVA and replaces the extrapolated 31.5 and 40 MVA rows by the published ones; table for the owner before it ships. It builds on pack 2026-12-22 (#3127, 110/33 kV). A second transformer is sized from the load behind it, not copied from the first. **Owner, 23 December (TRAFO-PRICE-1 and -2):** the library gets the 52 kV class prices for 16 to 40 MVA now, after #3127. 63 MVA (EUR 1,281,400) and 80 MVA (EUR 1,653,900, accepted by the finance gatekeeper, the 11 kV bay may be too small and too cheap) wait for the search (issue 08, condition 11). P0's fixed second transformer of 80 MVA is not in the library and stays. Existing projects keep their stored prices.
8. **A board in two sections with a coupler** (issue 37) is on offer wherever the switchgear line decides (issue 01, condition 9; issue 07, condition 4). Rule, prices of the bays and test cases are there.
9. **A second kind of engine with its own failure group** (issue 38) is on offer wherever engines carry the site.
10. **A larger grid connection** (issue 38), for any site whose connection is smaller than its load. Two inputs, both empty by default: the user's own connection cost, and the largest size the grid operator allows. **Offered only when both are typed;** no price or size is assumed. Up to that size the search may choose it. The result says that the operator has to confirm it.
11. **A second transformer at the grid connection** (issue 38; coordinator, 23 December) is a candidate like any other: tried with and without the other measures, for every site whose grid connection joins two voltages, read from the network, never from a template's name.
    - The standing transformer stays, one is added: own breaker on each side, own board section where the board has two, sized to carry the whole connection.
    - Price from the library: the smallest unit that carries it at the site's power factor, plus one bay each side. **A part without a price is named and the sum shown as "at least EUR ...";** then the design is not called the cheapest (as in issue 37). While the operator's own charge and a second line are empty, the result names them too, but they do not block the ranking. Both can be typed and then count in full.
    - **While one is empty, the answer says how far it may go:** "stays cheapest up to EUR x of further connection cost" (coordinator, 23 December). x is the distance, in the cost the ranking uses and shown as a purchase price, to the cheapest design that reaches the goal **without** the added transformer; another design with one carries the same unknown cost and is skipped. If there is no such design: "no other design reaches the goal". Data centre, by hand, at 633 EUR/kW: 4 + 2 with two transformers against 4 + 3 with one and a spare whose time the user has entered: 6.33 + 1.55 - 1.96 = about EUR 5.9 million before upkeep. Without a spare no design with one transformer reaches the goal.
    - **Finance gatekeeper, 23 December: acceptable on these conditions.** No output says plain "cheapest" while the operator's charge or the line is missing; the sentence with x is a field of the record. The next design and its price stand beside it. x comes from the yearly distance with the same real rate and the stated life, without upkeep of the operator's part, and is rounded down. x of 0 or less: not the cheapest. A design that also lacks an engine field follows the stricter rule and is not ranked as cheapest.
    - Hours (GK A2, final): each circuit 97.7 h/yr, both from one cause 1.5, both by chance the product. The line by its typed length: overhead 0.17 per km, land cable 0.94, sea cable 21 at 11 to 33 kV and 6.5 at 110 to 132 kV (GK A2, 24 December; sources in issue 44), double overhead line 0.03 for both at once. No length: "not decided", naming it. Two cables in one trench: never "reached".
    - Both circuits share the connection's limit; two rows do not add up.
    - A connection at one voltage has no transformer to double; there a second circuit is the measure. Its bad end is the breaker's alone (issue 30, point 10).
12. **A spare transformer, or an agreed delivery time,** counts once the user has entered or confirmed the hours: 0.0283 a year x those hours + 4.0 h/yr. 192 h may be shown as the example, marked as an estimate. Until then the row counts as without a spare, 97.7. The unit's price without bays.

## Tests, each with a mutant that fails it

- Every offered unit has a source for each figure that is set.
- The 2030 candidate costs what the 2030 file says.
- A changed cost reaches the ranking.
- Second transformer at the grid connection: offered on a made-up network with two voltages, not offered at one voltage; the standing one is still there afterwards; a missing bay price gives "at least" and never the cheapest. Spare: not offered without a time to put it in. The limit x: typed as the cost, it makes the two designs equal, and one euro more changes the cheapest; a charge just below x keeps the design first; a mutant that compares with the next design of any kind fails where that one has the added transformer too.
- Connection cost or allowed size empty: no larger connection is offered. Both typed: never chosen above the allowed size.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | generators, batteries, second site transformer, second transformer at the grid connection |
| Data centre, staged | the same, per purchase year |
| Microgrid | diesels, batteries, second hospital feeder |
| Microgrid, staged | the same with solar and wind, per purchase year |
| Hybrid plant | battery, second connection circuit or transformer; cable class missing in the library |
| Hydrogen | wind, solar, battery, fuel cell; add electrolyser, store, second connection |
| Hydrogen, staged | the same, per purchase year |
| Ammonia, staged | wind, solar, battery, electrolyser, store, tank; add second connection |
| Concentrator, staged | solar, battery, stockpile; add generator, second connection, spare mill; transformer class for the connection missing in the library |

**Second transformer at the grid connection, by template** (built and read on 23 December; prices of the library, 2025 euros):

| Template | Connection | Unit | Price with bays |
|---|---|---|---|
| Data centre | 132/33 kV, 40 MW | 50 MVA | 1,960,600 |
| Data centre, staged | 132/33 kV, 55 MW | 63 MVA | 2,064,800 |
| Hydrogen, both; ammonia | 220/110 kV, 200 MW | 250 MVA, 5,371,900 | 6,431,800 with a 220 kV bay of 716,300 (range 610,300 to 1,200,000; finance still reviews it, not in the library yet) |
| Concentrator, staged | 110/33 kV, 35 MW | 40 MVA | 1,866,200, once #3127 (110/33 kV) is on master |
| Hybrid plant | 110 kV on both sides | does not apply: a second circuit instead | cable class missing in the library |
| Microgrid, both | sea cable 33/11 kV, normally open, supplies nothing | does not apply | - |

## Finance gatekeeper: GO WITH CONDITIONS, 22 December. It holds over the text above.

1. **Money year: decided for (a) on 22 December,** issue 29 builds it. The text below stays as the reason. The refusal is an owner decision (2026-10-16, `_IC_ONE_MONEY` in `routers/results.py`), E1D-IPP-1 says no money-year package, and MONEY-YEAR-1 only corrected labels: condition 3 above cites it wrongly. The plant's own wind, solar and battery costs are 2025 values read as 2030 money too. (a) Recommended: convert every cost sourced in 2025 money to the project's `currency_year` at the case's own `capex` escalation, marked assumed, as `_to_base` in `services/finance/business_case.py` does; no rate means no figure, never 0 %; a user's cost only with a recorded money year; table before and after. (b) Keep the refusal: no finance after the hybrid plant's grid study. At 2 % its capex of EUR 128.35 million rises by about 13.4 million.
2. **Battery: do not calculate it back.** `bess_new` carries `inv_power_overnight` 213,927.9 EUR/MW (10 years) and `inv_energy_overnight` 189,861.0 EUR/MWh (25 years): 973,371.9 EUR/MW at 4 h, 4.867 million for 5 MW. Read them through `finance_case._parts`. Fixed O&M of 722 EUR/MW a year is extra. Only a user's battery without parts is calculated back, marked estimated. Investment is the first purchase; lifetime cost adds the new inverter after 10 years and the cells (IPP-BATT-1).
3. **Purchase years: yes.** Money year (2025) and purchase year in separate fields, no inflation in the path. 2027 linear, marked. Fixed O&M, lifetime and efficiency from the same year's file; a lifetime is never interpolated, take the earlier file's. Diesel genset: row `oil`, 458.18 EUR/kW in 2030. One named year for lookup, also in the finance case (`stage_capex_lead_years`). A new pack version, table for the owner. The new years' rows need their own rights check against LG20-CLEAR.
4. **Staged investment: show both, rank by the discounted one,** with base year, rate and money year named. Constant money is not discounted at the nominal 7 %: escalate first, or use the real 4.902 %. **REAL-RATE-1 (owner, 22 December):** the sizing solve uses constant prices at 7 %, the finance step a real 4.902 %; fixed first, in a PR of its own. The baseline solve and the ranking of sets use the same rate on the same money: 4.902 % real on constant money, or escalated costs at 7 %. Never a mix. The finance gatekeeper owns the ruling.

Tests: the battery at 973,371.9 from its parts; a cost without a recorded money year is never converted; no rate, no figure; a user's cost survives a pack update; the mark of the 2027 value reaches the result; 1.0 million each in 2027, 2030 and 2035 gives 3.000 as a sum and 2.548 discounted to 2027.
