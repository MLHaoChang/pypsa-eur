<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan for issue 37: a switchboard in two sections as a unit on offer

Status: GK GridSpine (12) gave GO for the network part with the changes worked in here; GK A2 and the finance gatekeeper are open. Owner decision BOARD-SPLIT-1.

The search may split any board of the site in two, with a coupler and second feeders, at a price. One rule for the hours and one for the price, both read from the network. No site and no template is named in the code.

## Built already (this branch)

`services/adequacy/board_faults.py`: from the layout (which breaker is on which section) to hours a year per section, coupler, load breaker and trip. Issue 37's hand-worked table is its test. The two scripts in `repro/` simulate the microgrid.

## Steps

**1. Rates from the shared table.** Every line's normal value and bad end comes from the one table of `claude/assumed-range-templates`. No number is typed in the module or in the tests of the sums. The issue's old table stays as a test of the layout rule, with its rates passed in.

**2. Which layouts are offered.** For each board with at least two infeeds (`can_split`):
- Units and feeders are dealt to the two sections in turn, per kind, largest first. Two feeders to the same place go to different sections. A load with one feeder goes to the section with more supply.
- A generator row that stands for several units has one breaker per unit, and its units are dealt out like single ones. Today's module counts one breaker per row; this step corrects that, with a test.
- For each load on the board: one feeder, or a second one from the other section.
- Boards are split independently, so a board behind another board (IT board, hospital) is an offer of its own.
- The layout is shown to the user. Other ways to deal the units are not tried, and the result says so.

**3. The share of a section fault that is short.** For each section of a chosen set, the engine runs once more without the units and feeders of that section and without any battery. The upper end of that run's range is the share. On the microgrid the engine gives 26.0 and 26.2 %, the event simulation 26.0 and 26.7 %, with diesels that always start.
- Leaving out batteries is on the safe side: with the battery left, it was 3 to 5 %.
- What is left must also fit through the remaining transformers and cables. Where the engine's run does not limit them, their rating is compared with the load and the rest counts as short.
- For a trip (4 h) the same share is used. GK A2 found 27.4 % for a 4 h event against 27.1 %, so the plan needs a rule for the difference (question 2).

**4. In the search (after PR 2).** The splits do not change the simulated outages of a set, only the added line, so each set is simulated once for all its layouts. The search takes the cheapest set and layout that proves the goal. It adds no look at fresh draws.

**5. Price.** One rule for every board:

| Part | Price | Source |
|---|---|---|
| Coupler | 1 bay up to its rated current, more bays above it (`campus_bays`, #3224) | library; that a coupler costs the same as a bay is **assumed** |
| Division of the board | 1 bay | **assumed**, no source found |
| Second feeder of a load | 1 bay at each end, plus length x cable price | library; the length is the first feeder's where the campus file states it, else an input, 1 km **assumed** |

All prices are read from the project's own library, where the user can change them (#3224, #3256). None is typed in the code.

- **Which bay.** The first of these that exists: the board's own short-circuit rating from the campus file; the lowest entry that covers the maximum fault current and the peak from the site's fault study, for the units of the set being priced; else the lowest entry, shown as "at least EUR ..., the site's fault level is not known". In that last case the split is also priced at the voltage's highest rating, and the result says so if the cheapest layout changes. If no entry is strong enough, the split has no price and is never offered as the cheapest.
- **Coupler's current:** the largest transfer between the sections, also with one infeed out.
- **Feeder cable:** current from the peak in MVA (the load's own power factor) against the cable's derated capacity as the campus study uses it; parallel cables when none carries it alone; each feeder carries the whole load. It must also withstand the short circuit (#3239) and keep the voltage drop.
- **A load or board at another voltage** needs a second transformer with its bays, not only a cable.
- **The outage of the feeder cable itself** is not in the hours today, except where the engine draws that feeder (the hospital's). It is named, and a common route of two feeders too. GK A2 is asked whether to count it instead (question 4).

Yearly cost: 1.5 % of the bays and 0.51 % of the cables, 40 years, the project's own rate, all from the library. Not priced, and named: separate rooms or fire walls, automatic transfer, protection that finds the faulted section, and wiring behind the load's terminals.

The split reaches the campus file and the campus investment, or its price is shown as an item of its own. Coupler, division and second feeders count once in the total.

**6. In the result.** The layout, its parts and prices, the hours per line, and these sentences where they apply:
- It holds only if a fault in one section cannot damage the other.
- It holds for repair around the clock.
- The coupler is closed in normal operation. After a section fault the other section stays supplied after a short voltage dip. This needs protection that finds the faulted section and opens the coupler first, such as busbar differential protection.
- Until issue 07 (condition 13): "Not checked: whether the cables and transformers of the other section carry the load alone." Once step 3 compares the ratings: "Compared by rating only, without a load flow."
- In island operation: "Not checked: whether the other section survives the sudden loss of the first one's units." No "reached" on an island until step 7 is in.
- The count ends at the load's terminals.
- No "reached" at a site whose generators start often, until the engine counts failed starts (E4-40).

The switchgear line and a network state of issue 07 never both count.

**7. Later: the island after a section fault.** The loss of a section with its units and loads becomes a case of the island frequency check, for the chosen design only. Input agreed with that check's session, after #3197, #3199, #3212 and #3215; a small PR of its own, built by that session.
- **Per section, by network name:** the generators, batteries, UPSs and loads lost. For a genset of several units split over both sections, how many are on each. Sizes, dispatch and stored energy come from the study.
- **For each load that stays:** "runs on" with two closed feeders (assumed here), or the time of its switch-over.
- **The check runs both sections** in the island hours it already looks at. Failed or not checked means not "reached". No grid-forming source left is a failure.
- **Named as not checked:** the voltage dip and how UPSs react to it, voltages and overloaded cables in the section that is left (issue 07, load flow, takes them), and whether the two sections stay in step until the coupler opens.

## Examples

Data centre, second transformer and 2 generators, every line at its bad end, failed starts not counted:

| Layout | h/yr | Added price, EUR |
|---|---|---|
| One board | 5.48 | 0 |
| Main board in two | 4.93 | 138,000 |
| + second feeders for cooling and offices | 3.33 | + 276,000, + 2 km of 33 kV cable |
| + IT board in two, the IT load fed from both | 2.11 | + 161,200 |

Prices at the lowest rating. The IT board is 4 bays at 11 kV: coupler, division, and one at each end of the IT load's second feeder; the length inside the building is taken as 0. The last row's hours are not checked by GK A2. The microgrid does not reach 3 h/yr at the bad ends in any layout (issue 37).

Microgrid, one feeder for the homes, every short hour counted, 650 years, library values for the other lines:

| Line | h/yr |
|---|---|
| Other outages, upper end, and a fault not cleared | 0.916 |
| Section with solar and the homes: 6 connections x 0.139 | 0.834 |
| Section with wind: 5 x 0.139 | 0.695 |
| Coupler | 0.139 |
| Trips, 2 x 0.10 | 0.200 |
| Hospital's board: 3 x 0.139 | 0.417 |
| Breakers of the homes and the hospital, 2 x 0.299 | 0.598 |
| **Sum** | **3.80** |

## Templates

| Template | Boards | Offered |
|---|---|---|
| Data centre | 33 kV main board; 11 kV IT board | main board yes; IT board once it has a second transformer |
| Data centre, staged | same | same, per period |
| Microgrid | 11 kV island board; hospital's board | island yes; hospital once it has a second feeder |
| Microgrid, staged | same | same, per period |
| Hydrogen hub | 110 kV hub | yes, for the electric load; the product goal waits for issue 16 |
| Hydrogen hub, staged | 110 kV hub | same, per period |
| Ammonia, staged | 110 kV hub | same, per period |
| Concentrator, staged | 33 kV site board | not while the grid is its only infeed; yes with a generator or second connection |
| Hybrid plant | - | does not apply: no load of its own; its delivery goal waits for issue 16 |

## Tests, each with a mutant that fails it

- The three of issue 37, and the module's own.
- Two boards split in the same design: each line counted once.
- A second feeder removes the load's breaker line and adds one connection and its price.
- A site where the split never pays: the search keeps one board.
- An extra generator that moves the board to the next rating; an unknown fault level; no entry strong enough.
- A coupler above one bay's rated current; a second feeder across two voltages; a power factor below 1 that needs the next larger cable.
- The price's parts are in the total once, not twice and not never.
- No name of a template or element changes a result (renamed network, same figures).

## Questions

1. **GK A2:** is dealing the units in turn enough, or must the search try other ways to deal them?
2. **GK A2:** for the 4 h trip, is the long-run share accepted with the small difference named, or do you want a share per duration?
3. **Finance:** is one bay for the division acceptable as an assumed price until a quote or a source exists?
4. **GK A2:** is the outage of a load's only feeder cable counted (failures per km x length x repair), or named with no "reached" at that load?

## Left out

A coupler that is open in normal operation (lower fault level, but a transfer with interruption), a third section, a double busbar, a bus tie by cable between two rooms, and repair in normal working hours (430 h).
