<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 37 A switchboard in two sections as a unit on offer

Status: being built since 30 December (session_01G7qCukjjTZAWKi4YXhmQHe), three slices: hours; price; search and result. Plan has all three GOs (23 December)
Size: M
Review: GK A2, GK GridSpine, finance gatekeeper
Blocked by: nothing; slice 3 agrees its files with PR 0 of issue 47. Offered from P0's own list first; 06 takes it over later

**Goal:** The search can choose and price a board in two sections with a coupler, at any site and for any board.

**Why:** with every effect of known size counted (issue 01, condition 12), adding generators never brings the upper end under 3 h/yr on the data centre, since each one adds its own connection (a 4th generator raises the assumed faults from 2.97 to 3.07). On the microgrid a second diesel gives 4.49 at the bad ends, so it isn't decided either. P0 can only name the remedy, not offer it.

## Conditions

1. Offered for every board that several units or loads share, read from the network, not by template.
2. Its effect follows from the layout: which units and loads hang on each section, what one section carries alone, and the coupler's own faults (one that takes out both sections included).
3. **A load fed from one section only is still lost with that section.** So the offer states whether each critical load gets a second feeder and breaker, and prices them. The breaker that alone feeds a load (0.80 h/yr each at the bad end) stays until then.
4. Price per part, bays, coupler and second feeders, with sources; assumed where none is found.
5. In the first slice's method it changes the switchgear line; with issue 07 it is a real network state. Never both.

6. **Asked per set, not once per site** (planning lead, 30 December): a bought transformer or unit can make a board splittable, and the best split depends on the set's units.
7. **Set and layout together** count in the order by cost, in "cheapest", in "proven" and in the stored record (new schema version).
8. The split replaces the board line of `known_effects.py`, it isn't added. The feeder cable's own outage goes onto every layout, one board included, in one PR.
9. Not stated whether a board stands: treated as standing, and the missing fact is named.

## The rule (GK A2, 23 December)

Upper end, read from the network:

1. **Section fault:** each section has its own connections x the value per connection. It takes out everything fed only from that section, and the units on it.
2. **Coupler:** one more connection, which takes out both sections. On the safe side; no published coupler figures were found.
3. **Load fed from one section:** its own section and the coupler count. If the goal covers loads on both sections, both count, and the hours rise by the coupler.
4. **Load fed from both:** a section fault counts only for the hours in which the other section can't carry the load with its own units and feeders. The coupler always counts. The two feeders' own breakers no longer count alone.
   - **A board fault and a grid outage at the same time** (planning lead; confirmed with changes by GK A2, 28 December; #3439 judges a section loss in hours with the grid only). On a site with a grid it goes on the **bad end as a line of its own**, as if the whole site were lost: **2 x connections x C x H / 8,760.**
     - Twice, because either may come first; no other board line counts either order. Nothing is subtracted.
     - C = 0.139 h/yr per connection, from 87 h per repair, as in every other board line (repair around the clock). H = the grid's whole bad end in the same result: supply, transformers, cables and breakers.
     - By hand, 10 connections: H 97.7 gives **0.031 h/yr**, H 2.6 gives 0.0008. Mutants: only one order; H of the transformer alone.
     - Number of outages, both orders: connections / 650 x H / 8,760, plus grid outages a year x connections x C / 8,760.
     - "Reached" is judged with this line in. Then the sentence of #3439 stands beside it, in these words: "Not checked: a board fault and a grid outage at the same time. It is counted as a loss of the whole site."
     - Without the line, or where a value it needs is not known: not "reached" but "not decided", naming it. For "Validated" the case is a line of known size (VALIDATED-1), not an open check.
     - Mutant: the sentence without the line.
5. **The load's own board stays**, in full, plus one connection for each second feeder.
6. **Protection that trips without a fault** counts per section, by the same rule.
7. A transfer with an interruption makes each section fault one more outage in the frequency goal.
8. It holds only if a fault in one section can't damage the other (separate compartments).

**The range takes the bad end of the source:** one fault in 650 years, 0.139 instead of 0.103 h/yr per connection ("certify only if proven", ASSUMED-RANGE-1). With it, no set below without two sections reads "reached". The other lines have their bad ends too since 23 December (issue 01, condition 12).

**Test cases,** calculated by hand by GK A2, goal 3 h/yr, with **only the board at its bad end** and the library values for the other lines. They test the layout rule; what decides is in the next section. The low end stays the simulated one.

| Case | Low | High at 890 years | High at 650 years | Bays, source end only |
|---|---|---|---|---|
| Data centre, one feed per load, cooling and offices both on the grid's section | 0.26 | 2.75 | 3.18 | 1, EUR 69,000 |
| Same, but on different sections | 0.26 | 3.37 | 3.98 | 1, EUR 69,000 |
| Data centre, two feeds for cooling and offices | 0.26 | 2.15 | 2.58 | 3, EUR 207,000 |
| Microgrid, one feed for the homes | 0.7 | about 2.8 | about 3.2 | 1, EUR 40,300 |
| Microgrid, two feeds for the homes | 0.7 | about 2.1 | about 2.3 | 2, EUR 80,600 |

- **Data centre:** 12 connections count: 7 on the grid's section, the coupler, 4 on the IT board. It can't lose the section with the grid connection: the other has 30 MW of generators, and the site always needs 43 to 52 MW.
- **Microgrid:** 2 diesels per section, solar on one, wind on the other. After losing a section the site is short in about 26 % of the hours of the one modelled week, battery not counted. If every such hour counted, the highs would be 3.26 (one feed) and 3.06 (two feeds) at 890 years, and 3.80 and 3.64 at 650, so the microgrid would miss the goal. The simulation is below.
- Not priced: cables, the board's own division, breakers at the load.
- All of it rests on prototype runs of one repeated week, without load flow, with units that always start.

## With every line at its bad end

**Data centre**, second transformer and 2 generators (P0, 23 December; both follow from the table above and issue 01, condition 12):

| Layout | Upper end, h/yr |
|---|---|
| One board | 5.48 |
| Two sections, one feed per load, cooling and offices on the grid's section | 4.93 |
| Two sections, two feeds for cooling and offices | 3.33 |
| The same, IT board in two sections as well | 2.11 (confirmed by GK A2; failed starts not in it) |
| The last two with 1 engine beside the grid connection and 5 on the other section | about 2.5 and about 1.3 (GK A2) |

**So the main board in two sections alone does not bring the data centre under 3.** In the 3.33, the IT load's own breaker is 0.80 and its board's four connections 0.56. The next remedy is the same as on the microgrid: the IT board in two sections as well, fed from both, for EUR 198,800 more. Condition 1 covers it: any board, also one behind another.

These rows use the typed 3 % for the gas engines. At their bad end, and by how the engines are dealt to the two sections: issue 38. **Dealing them in turn is not good enough there:** 4 + 3 engines of two kinds give 2.8 with 3 beside the grid connection and 2.0 with 1. **The feeder cables' own outage is not counted in any row of this issue yet;** once the shared table has it, all rows rise, those with one feeder most.

**Microgrid**, 1 added diesel, battery, two hospital feeders, homes fed from both sections. Figures of GK A2, 23 December, 14:07Z; they replace all earlier ones. One board fault in 650 years:

| Diesels out of service | Joint failures and failed starts | Main board in two | Hospital's board in two as well |
|---|---|---|---|
| 5 % typed, 48 h | normal shares | 3.2 | 2.1 |
| 5 % typed, 48 h | joint running failures at the bad end | 5.3 | 4.2 |
| 5 % typed, 48 h | failed starts at the bad end too, total kept at 5 % | not recalculated | about 4, so they add nothing (GK A2's correction; 5.3 and 6.4 had counted joint failed starts four times) |
| **12.31 %, 478 h: the bad end, decides** | failed starts already inside, not added | not calculated, higher | 19.9 (13.0 at normal shares); planning lead 16.8 (11.5), issue 38 |

- **No row at a bad end reaches 3 h/yr.** The 5 % rows only show what the typed value would give; it has no source. Ways out: the site's own engine records, or a second kind of engine (issue 38).
- One board: 5.93 before joint running failures were counted; not recalculated.
- The count ends at the hospital's terminals; the board inside the building is not counted.
- **No "reached" from this offer at a site whose generators start often, until the engine counts failed starts.**
- Sources: start failures, Marqusee and Jenket 2020, table 3, OSTI 1659849; several together, NRC, CCF Parameter Estimations 2010 Update, p. 329 (start) and p. 331 (running).
- Homes with one feed and only the main board split: a miss in every row of the first version (4.46 to 6.04), which counted failed starts twice; not recalculated.
- Batteries full at the start of every week: no effect found on this site, 0.287 for one week and 0.293 for 52 in a row, both ± 0.022.
- Price: below, "Prices". Both boards in two: + 475,900 on the one-board design of 1,503,500, about 32 %.

## What made up the upper end before the bad ends (sums confirmed by GK A2)

| Part, h/yr | Data centre, 2nd transformer, 2 generators | Microgrid, 1 diesel, 2nd feeder |
|---|---|---|
| Simulated outages, upper end | 0.30 | 0.91 |
| Faults on the boards, 16 and 14 connections x 0.103 | 1.65 | 1.44 |
| Breakers that alone feed a load, 3 and 2 x 0.30 | 0.90 | 0.60 |
| Cooling | 0.20 | - |
| Protection that trips without a fault | 0.10 | 0.10 |
| Breaker that fails to open | 0.015 | 0.006 |
| **Sum, goal 3** | **3.16** | **3.06** |

**At the bad ends no single better figure settles it:** even with no load breaker counted, the data centre stays at 3.08 and the microgrid at 3.16 (from 5.48 and 4.76). At the library values above, one changed at a time:

- **Board faults: yes, either way.** The source gives one failure in 890 years, with a range of 650 to 1,450. At 1,450 the sums are 2.56 and 2.53, reached; at 650 they are 3.74 and 3.56. 0.093 h/yr per connection is enough on the data centre, 0.098 on the microgrid. All of it holds only for repair around the clock.
- **Load breakers:** 0.24 instead of 0.30 each is enough on the data centre, 0.27 on the microgrid.
- **Cooling** (judgement): at 0.03 the data centre reaches the goal, by itself. **Protection** (judgement): at 0.04 the microgrid does; on the data centre it is too small to settle it.

**Prices** (finance gatekeeper's GO, 23 December; they replace all earlier ones; protection that finds the faulted section included; parts and sources in `issue-37-plan.md` on `claude/board-two-sections`):

| Split | EUR (2025) |
|---|---|
| Microgrid, main board, with a second feeder of 1 km for the homes | 277,100 |
| Hospital's board, or the data centre's IT board | 198,800 |
| Data centre, main board; second feeders for cooling and offices come on top (276,000 + 2 km of 33 kV cable) | 147,000 |

**They hold for a new board only. For a board that already stands** (coordinator, 23 December; the owner has been told):
- The design is shown with its hours and the price "at least EUR ..., the rebuild and its outage are not in it".
- **Three fields, all empty by default** (finance gatekeeper, 23 December): the rebuild's price, its outage in hours, and what that outage costs in EUR (0 is allowed but has to be entered). Until all three are filled in, the design is never called the cheapest, and the result names what is missing.
- Price and outage cost are two one-off lines in the year of the rebuild. The outage cost is an expense, not part of the asset. The value of lost load is not used for it.
- The hours and MWh of the outage are shown for information, with "Planned outage, not part of the reliability figure."
- If no design with a complete price reaches the goal, the answer says that first and then shows this one.
- Whether a board stands is a fact of the site, shown and editable.

## Until it is there (P0)

The result names the remedy without a figure or a price, and says how much of the goal the effects of known size take alone, so that nobody adds generators in vain.

## Tests, each with a mutant that fails it

- Two sections, load on one: that section's fault still counts for it.
- Load on both: one section's fault does not count, a coupler fault that takes both does.
- A site with one unit on the board: not offered.
- A board that stands: never the cheapest while one of the three fields is empty, an entered 0 counts as filled in; with all three it is ranked by its full cost. The outage's hours do not change the reliability figure, its cost does not enter the asset's value.

## Templates (ALL-TEMPLATES-1)

To be filled in by the plan, all nine; data centre and microgrid first.
