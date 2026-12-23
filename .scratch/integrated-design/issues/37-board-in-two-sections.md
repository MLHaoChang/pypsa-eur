<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 37 A switchboard in two sections as a unit on offer

Status: ready-for-agent; the owner wants it next (BOARD-SPLIT-1, 23 December); plan first
Size: M
Review: GK A2, GK GridSpine, finance gatekeeper
Blocked by: plan: -. Code: 01 (P0's PR 2). Offered from P0's own list first; 06 takes it over later

**Goal:** The search can choose and price a board in two sections with a coupler, at any site and for any board.

**Why:** with every effect of known size counted (issue 01, condition 12), adding generators never brings the upper end under 3 h/yr on the data centre, since each one adds its own connection (a 4th generator raises the assumed faults from 2.97 to 3.07). On the microgrid a second diesel gives 2.75 at one board fault in 890 years, but 3.29 at 650, so it isn't decided either. P0 can only name the remedy, not offer it.

## Conditions

1. Offered for every board that several units or loads share, read from the network, not by template.
2. Its effect follows from the layout: which units and loads hang on each section, what one section carries alone, and the coupler's own faults (one that takes out both sections included).
3. **A load fed from one section only is still lost with that section.** So the offer states whether each critical load gets a second feeder and breaker, and prices them. The breaker that alone feeds a load (0.30 h/yr each) stays until then.
4. Price per part, bays, coupler and second feeders, with sources; assumed where none is found.
5. In the first slice's method it changes the switchgear line; with issue 07 it is a real network state. Never both.

## The rule (GK A2, 23 December)

Upper end, read from the network:

1. **Section fault:** each section has its own connections x the value per connection. It takes out everything fed only from that section, and the units on it.
2. **Coupler:** one more connection, which takes out both sections. On the safe side; no published coupler figures were found.
3. **Load fed from one section:** its own section and the coupler count. If the goal covers loads on both sections, both count, and the hours rise by the coupler.
4. **Load fed from both:** a section fault counts only for the hours in which the other section can't carry the load with its own units and feeders. The coupler always counts. The two feeders' own breakers no longer count alone.
5. **The load's own board stays**, in full, plus one connection for each second feeder.
6. **Protection that trips without a fault** counts per section, by the same rule.
7. A transfer with an interruption makes each section fault one more outage in the frequency goal.
8. It holds only if a fault in one section can't damage the other (separate compartments).

**The range takes the bad end of the source:** one fault in 650 years, 0.139 instead of 0.103 h/yr per connection ("certify only if proven", ASSUMED-RANGE-1). With it, no set below without two sections reads "reached". The other assumed lines (breaker that alone feeds a load 0.30, cooling 0.20, protection 0.10) have no bad end yet; until they do, "reached" names them as assumed.

**Test cases,** calculated by hand by GK A2, goal 3 h/yr. The low end stays the simulated one.

| Case | Low | High at 890 years | High at 650 years | Bays, source end only |
|---|---|---|---|---|
| Data centre, one feed per load, cooling and offices both on the grid's section | 0.26 | 2.75 | 3.18 | 1, EUR 69,000 |
| Same, but on different sections | 0.26 | 3.27 | 3.88 | 1, EUR 69,000 |
| Data centre, two feeds for cooling and offices | 0.26 | 2.15 | 2.58 | 3, EUR 207,000 |
| Microgrid, one feed for the homes | 0.7 | about 2.8 | about 3.2 | 1, EUR 40,300 |
| Microgrid, two feeds for the homes | 0.7 | about 2.1 | about 2.3 | 2, EUR 80,600 |

- **Data centre:** 12 connections count: 7 on the grid's section, the coupler, 4 on the IT board. It can't lose the section with the grid connection: the other has 30 MW of generators, and the site always needs 43 to 52 MW.
- **Microgrid:** 2 diesels per section, solar on one, wind on the other. After losing a section the site is short in about 26 % of the hours of the one modelled week, battery not counted. If every such hour counted, the highs would be 3.26 (one feed) and 3.06 (two feeds) at 890 years, and 3.85 and 3.64 at 650, so the microgrid would miss the goal: a simulation has to confirm these rows.
- Not priced: cables, the board's own division, breakers at the load.
- All of it rests on prototype runs of one repeated week, without load flow, with units that always start.

## What makes up the upper end (sums confirmed by GK A2)

| Part, h/yr | Data centre, 2nd transformer, 2 generators | Microgrid, 1 diesel, 2nd feeder |
|---|---|---|
| Simulated outages, upper end | 0.30 | 0.91 |
| Faults on the boards, 16 and 14 connections x 0.103 | 1.65 | 1.44 |
| Breakers that alone feed a load, 3 and 2 x 0.30 | 0.90 | 0.60 |
| Cooling | 0.20 | - |
| Protection that trips without a fault | 0.10 | 0.10 |
| Breaker that fails to open | 0.015 | 0.006 |
| **Sum, goal 3** | **3.16** | **3.06** |

**Would better data for one effect settle it?** Calculated, one changed at a time:

- **Board faults: yes, either way.** The source gives one failure in 890 years, with a range of 650 to 1,450. At 1,450 the sums are 2.56 and 2.53, reached; at 650 they are 3.74 and 3.56. 0.093 h/yr per connection is enough on the data centre, 0.098 on the microgrid. All of it holds only for repair around the clock.
- **Load breakers:** 0.24 instead of 0.30 each is enough on the data centre, 0.27 on the microgrid.
- **Cooling** (judgement): at 0.03 the data centre reaches the goal, by itself. **Protection** (judgement): at 0.04 the microgrid does; on the data centre it is too small to settle it.

**Cost of the board in two sections:** library bays cost EUR 69,000 (33 kV) and 40,300 (11 kV) each. Bays at the source end are in the table; cables, the board's own division and breakers at the load are open, so there is no total yet.

## Until it is there (P0)

The result names the remedy without a figure or a price, and says how much of the goal the effects of known size take alone, so that nobody adds generators in vain.

## Tests, each with a mutant that fails it

- Two sections, load on one: that section's fault still counts for it.
- Load on both: one section's fault does not count, a coupler fault that takes both does.
- A site with one unit on the board: not offered.

## Templates (ALL-TEMPLATES-1)

To be filled in by the plan, all nine; data centre and microgrid first.
