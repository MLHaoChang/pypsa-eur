<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan for issue 37: a switchboard in two sections as a unit on offer

Status: GO by GK A2 (14), GK GridSpine (12) and finance (3), 23 December; their changes are worked in. Owner decision BOARD-SPLIT-1.

The search may split any board of the site in two, with a coupler and second feeders, at a price. One rule for the hours and one for the price, both read from the network. No site and no template is named in the code.

## Built already (this branch)

`services/adequacy/board_faults.py`: from the layout (which breaker is on which section) to hours a year per section, coupler, load breaker and trip. Issue 37's hand-worked table is its test. The two scripts in `repro/` simulate the microgrid.

## Steps

**1. Rates from the shared table.** Every line's normal value and bad end comes from the one table of `claude/assumed-range-templates`. No number is typed in the module or in the tests of the sums. The issue's old table stays as a test of the layout rule, with its rates passed in.

**2. Which layouts are offered.** For each board with at least two infeeds (`can_split`):
- **Every split by number per kind is tried** (equal units are interchangeable); two feeders to the same place go to different sections. It needs no draws: without a battery, the share of a section fault that is short follows exactly from the units' outage table and the load. The lowest sum of hours wins; at a tie, the more balanced split. Above a limit of combinations, the best one found is taken and the result says so.
- It matters: on the data centre one engine beside the grid connection and five on the other section give 0.70 h/yr for the main board, three and three give 1.39 (grid 40 MW, six engines of 10 MW, 5 % out, load feeders doubled). Built: `services/adequacy/board_split.py`. The planning lead's own script gives the same within 0.01, with the sun lost together with its section.
- On staged sites a unit stays on its section in later periods; only new units are dealt.
- Two circuits of one grid connection are two rows and can go to different sections. They share one limit, the connection's rating (`SharedLimit`), and one outage that takes both (the line outside, a common cause at both transformers), on top of each circuit's own (issue 38).
- The table takes the engines as independent, so joint failures are missing from the choice; the engine run of step 3 has them. No set is skipped because a smaller one did well: more engines are not always better when they fail together and hang on boards (issue 38).
- One generator row is one machine with one breaker, as in the reliability engine; the sizing adds units as rows of their own. So a row is never split over both sections.
- Exception: the campus file can state several machines in one row (`unit_mw` below the rating). Then the hours count one breaker for all of them, which is too few, and the island check answers "not checked". The split of such a board is shown with that reason and never reads "reached", until each machine has its own row.
- For each load on the board: one feeder, or a second one from the other section.
- Boards are split independently, so a board behind another board (IT board, hospital) is an offer of its own.
- The layout is shown to the user, who can move a unit; the hours follow.

**3. Confirming the share.** For each section of the chosen layout, the engine runs once more, with the same rates, joint failures and bad ends as the set's own run, without the units and feeders of that section and without any battery. The upper end of that run's range is the share. On the microgrid the engine gives 26.0 and 26.2 %, the event simulation 26.0 and 26.7 %, with diesels that always start.
- Leaving out batteries is on the safe side: with the battery left, it was 3 to 5 %.
- What is left must also fit through the remaining transformers and cables. Where the engine's run does not limit them, their rating is compared with the load and the rest counts as short.
- It calls the simulation directly, not the whole reliability study: the study solves the network first, and without a section's units that solve can be infeasible, so no share would come out (seen on the data centre without its grid section).
- The board stays one bus in the network. The sections and the coupler are never drawn as buses with a tie, which the simulation refuses today when both have units (E4-45).
- **Two transformers in parallel share the power by impedance, not freely.** The templates' transformers are Links, so the solve and the simulation let each carry up to its rating. The pair's limit is therefore set from the impedances: each carries its share of 1/x (on a common base), and the first one at its rating limits both. By hand: 30 and 30 MW with 0.1 and 0.2 on the same base carry 45 MW, not 60. A test has 30 + 20 MW.
  - It holds while the coupler is closed. With one section lost, the transformer left carries up to its own rating.
  - Until this is built, only a second transformer equal to the first (rating and impedance) is offered, and the result says that the two are taken as equal. They stay Links until E1-41 and E1-42 are fixed.
  - An equal pair needs the load flow too, with both in and with one of them out (coordinator).
  - The load flow itself is condition 13 of issue 07; it needs the built impedances too.
- For a trip (4 h) the long-run share is used; the difference is 0.001 h/yr here (a note in the code).

**4. In the search (after PR 2).** The splits do not change the simulated outages of a set, only the added line, so each set is simulated once for all its layouts. The search takes the cheapest set and layout that proves the goal. It adds no look at fresh draws.

**5. Price.** One rule for every board:

| Part | Price | Source (Ei Normvärdeslista 2024-2027, SEK 2022 x 0.10378) |
|---|---|---|
| Coupler | bay that couples two busbar sections, with breaker, plus its control: EUR 44,700 (11 kV), 69,000 (33 kV); more bays above its rated current (`campus_bays`, #3224) | SF-1-8 + KF-1-1; SF-3-8 + KF-2-1 |
| Division | the same with a disconnector: 32,400 (11 kV), 36,900 (33 kV) | SF-1-7; SF-3-7 |
| Coupler with its busbar section, 110 kV | 112,000, **assumed**: that the row means one busbar is our reading; for two busbars it is 285,200 | SF-7-13 + KF-2-1; SF-7-14 |
| Protection that finds the faulted section, once per split board | 41,100; **assumed** below 84 kV, where the list has no row | KF-8-2 |
| Second feeder of a load | 1 feeder bay at each end, plus length x cable price | library; the length is the first feeder's where the campus file states it, else an input, 1 km **assumed** |

The new rows become library entries of their own, editable, with their source. That the coupler bay and the disconnector bay together make up the whole division is our reading, and the note says so.

All prices are read from the project's own library, where the user can change them (#3224, #3256). None is typed in the code.

- **Which bay.** The first of these that exists: the board's own short-circuit rating from the campus file; the lowest entry that covers the maximum fault current and the peak from the site's fault study, for the units of the set being priced; else the lowest entry, shown as "at least EUR ..., the site's fault level is not known". In that last case the split is also priced at the voltage's highest rating, and the result says so if the cheapest layout changes. If no entry is strong enough, the split has no price and is never offered as the cheapest.
- **Coupler's current:** the largest transfer between the sections, also with one infeed out.
- **Feeder cable:** current from the peak in MVA (the load's own power factor) against the cable's derated capacity as the campus study uses it; parallel cables when none carries it alone; each feeder carries the whole load. It must also withstand the short circuit (#3239) and keep the voltage drop.
- **A load or board at another voltage** needs a second transformer with its bays, not only a cable.
- **A board that already stands** (a fact of the site, shown and editable): the price reads "at least EUR ..., the rebuild and its outage are not in it". Three fields, empty by default (finance): the rebuild's price, the length of its outage in hours, and what the outage costs in EUR (lost production, rented generators; 0 is allowed but has to be entered). Until all three are filled in, the design is never called the cheapest, and the result names what is missing; then it is ranked by its full cost.
  - Price and outage cost are two one-off lines in the year of the rebuild, counted once in the search, the campus investment and the investment case. The outage cost is an expense of that year: no upkeep, renewal, depreciation or end value.
  - For information: the hours and the MWh the load would have used, "Planned outage, not part of the reliability figure." The value of lost load is not used.
  - Tests: all three needed; an entered 0 counts as filled in; the outage cost is in the total once and in no yearly or depreciation line; the reliability figure is the same with and without it.
  - If no design with a complete price reaches the goal, the page says that first and then: "splitting your existing board would bring ... h/yr; enter a price for the rebuild and the search can weigh it".
  - The microgrid template's board stands already, so this applies to it.
- **Assumed part:** shown in EUR beside the total. If the cheapest layout changes when the assumed parts cost twice as much, the result says so.

Yearly cost: 1.5 % of the bays and 0.51 % of the cables, 40 years, all from the library; the same real rate the sizing uses for every other asset, brought to the project's money year like the other library prices. Not priced, and named: separate rooms or fire walls, automatic transfer, and wiring behind the load's terminals.

The split reaches the campus file and the campus investment, or its price is shown as an item of its own. The search, the campus investment and the investment case take the same parts from one function, each once.

**5b. The feeder cable's own outage is counted** (GK A2), from two rows of the shared table (`other-lines.md`):

| Row | Normal | Bad end |
|---|---|---|
| MV feeder cable, per km | 1/49.4 a year x 95.5 h = 1.93 h/yr | 1/33.4 x 168 h = 5.03 |
| MV cable termination, each, two per cable | 1/3300 x 25 h | 1/1130 x 451 h = 0.40 |

- Per load with its own feeder: length x the first row plus two terminations. 1 km: 1.95 h/yr, 5.8 at the bad end. At the bad end one feeder alone passes 3 h/yr from about 0.45 km on.
- Without a stated length 1 km, named as assumed. 0 km inside a building: no cable row, and `cable_feeder` refuses 0, so that case is handled here.
- Joints are not counted up to 2 km; above, 0.05 h/yr for each 500 m.
- Not where the engine already draws the feeder (the hospital's). With two feeders, both out at once counts by the product; a common route is named.

**6. In the result.** The layout, its parts and prices, and the hours per line. For each section of a split board, from the first version of the record on (`section_results`), because step 7 and issue 38 read it:
- what stands on it, and how many units of each kind (engines per group of joint failures, batteries, grid circuits);
- the share of its faults' hours in which the rest is short;
- what its fault takes from the other section: the names lost, the loads a source of their own still feeds, the loads that stay through a second feeder;
- the island check of that loss: passed, failed or not checked, with the reason. "Not checked" until step 7 is in. An old record without it reads as not checked, never as passed.

And these sentences where they apply:
- It holds only if a fault in one section cannot damage the other.
- It holds for repair around the clock.
- The coupler is closed in normal operation. After a section fault the other section stays supplied after a short voltage dip. This needs protection that finds the faulted section and opens the coupler first, such as busbar differential protection.
- Until issue 07 (condition 13): "Not checked: whether the cables and transformers of the other section carry the load alone." Once step 3 compares the ratings: "Compared by rating only, without a load flow."
- In island operation: "Not checked: whether the other section survives the sudden loss of the first one's units." No "reached" on an island until step 7 is in.
- The count ends at the load's terminals.
- No "reached" at a site whose generators start often, until the engine counts failed starts (E4-40).

The switchgear line and a network state of issue 07 never both count.

**7. Later: the island after a section fault.** The loss of a section with its units and loads becomes a case of the island frequency check, for the chosen design only. Input agreed with that check's session, after #3197, #3199, #3212 and #3215; a small PR of its own, built by that session.
- **Per section, by network name:** the generators, batteries, UPSs and loads lost. A row is never split over both sections. Sizes, dispatch and stored energy come from the study.
- **For each load that stays:** "runs on" with two closed feeders (assumed here), or the time of its switch-over.
- **The check runs both sections** in the island hours it already looks at. Failed or not checked means not "reached". No grid-forming source left is a failure.
- **Named as not checked:** the voltage dip and how UPSs react to it, voltages and overloaded cables in the section that is left (issue 07, load flow, takes them), and whether the two sections stay in step until the coupler opens.

## Examples

Data centre, second transformer and 2 generators, every line at its bad end, failed starts not counted:

| Layout | h/yr | Added price, EUR |
|---|---|---|
| One board | 5.48 | 0 |
| Main board in two, units dealt three and three | 4.93 | 147,000 |
| + second feeders for cooling and offices | 3.33 | + 276,000, + 2 km of 33 kV cable |
| + IT board in two, the IT load fed from both | 2.11 | + 198,800 |
| The last two with one engine beside the grid connection | about 2.5 and about 1.3 (GK A2) | the same |

**These hours leave out the feeder cables' own outage,** so all of them rise, the rows with one feeder most; they are worked out again once the shared table has the row. Prices at the lowest rating, protection included; the length inside the building is taken as 0.

Microgrid (11 kV), **as a new site**; the template's board stands already, so there these are "at least" prices: main board in two with a second feeder for the homes 277,100 (coupler 44,700, division 32,400, two bays 80,600, 1 km of cable 78,300, protection 41,100); hospital's board in two 198,800. It does not reach 3 h/yr at the bad ends in any layout (issue 37).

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
- Data centre, one and five engines against three and three: GK A2's table.
- A feeder the engine draws is counted once; two feeders with 0 km add nothing.
- An existing board: never the cheapest until all three fields are filled in; then ranked by its full cost.
- The price's parts, the second feeder included, are in the total once, not twice and not never.
- No name of a template or element changes a result (renamed network, same figures).

## Left out

A coupler that is open in normal operation (lower fault level, but a transfer with interruption), a third section, a double busbar, a bus tie by cable between two rooms, and repair in normal working hours (430 h).
