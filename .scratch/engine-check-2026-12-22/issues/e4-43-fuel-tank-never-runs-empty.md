<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-43 A fuel tank never runs empty in the outage simulation

Status: ready-for-agent
Rank: A proposed (GK A2 confirms)
Found by: the builder of E4-39

A generator with a tank for 24 hours counts in the sampled years as able to run through an outage of any length. The hours short, and every upper end built on them, can be too low where a unit with its own tank carries a long outage. The second engine type (issue 38) rests on such a tank.

**Do:** carry the tank's level through the simulated outage like a battery's, with refilling at a stated delivery time, marked assumed. The tank size is already decided as an input (FUEL-TANK-1). Several units on one tank share it. Agree with GK A2 how the exact method and the upper ends treat it.

**Until then:** a named limit in the result: "assumes the fuel lasts through every outage".

**Done when:** a hand-calculated outage longer than the tank agrees; with a very large tank nothing changes; the nine templates are shown before and after.

## Delivery time and tank size: sources (2026-12-23)

- BBK (German federal civil protection office), "Notstromversorgung in Unternehmen und Behörden", Praxis im Bevölkerungsschutz Band 13, p. 17: emergency power for 72 hours without further fuel; 72 hours are "voraussichtlich genügend Puffer" to arrange a delivery and refuel.
- BBK, "Treibstoffversorgung bei Stromausfall", Band 18, p. 16 and 68: the authorities expect operators to last 72 hours without delivery, and would arrange supplies only after that.
- Ericson and Olis, "A Comparison of Fuel Choice for Backup Generators", NREL/TP-6A50-72509, 2019, PDF p. 18: critical facilities such as hospitals must store 48 to 96 hours of fuel (it cites NFPA 110). It knows of no data on how likely a resupply is in a long outage. 2 of 14 hospitals that lost power in Hurricane Sandy ran short of fuel.

72 h is a planning figure for how long to expect no delivery. Nobody has measured the delivery time, so it reads "assumed".

## Effect on the nine templates

**Own simulation, not the app's result.** 600 years each, hourly, the sizes the study gives each template on master, tank full at the start, refilled D hours after the first burn. "No delivery" is none while the grid is out; off grid, one tank for the year. The staged data centre's transformer is left out: its outages have nothing to do with fuel.

H2 hub, H2 hub staged, ammonia, concentrator and IPP hybrid have no gensets: no change.

Hours short a year:

| Template | Tank (MWh of electricity) | Endless fuel (today) | D = 24 h | D = 72 h | No delivery |
|---|---|---|---|---|---|
| Data centre | 960 (24 h at full output) | 18.4 | 18.4 | 18.4 | 18.4 |
| Data centre staged 2027 | 960 | 0 | 0 | 0 | 0 |
| Data centre staged 2030 | 960 | 1.2 | 1.2 | 2.7 | 2.6 |
| Data centre staged 2035 | 960 | 18.4 | 18.4 | 18.4 | 18.4 |
| Microgrid, off grid | 216 (24 h at full output) | 0.1 | 0.1 | 0.1 | 2,826 |
| Microgrid, off grid | 41 (24 h of the hospital's peak) | 0.1 | 417 | 1,984 | 2,859 |
| Microgrid staged, 2027 / 2030 / 2035 | 216 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 303 / 0 / 153 |
| Microgrid staged, 2027 / 2030 / 2035 | 41 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 85 | 306 / 0 / 155 |

In the data centre four gensets of 10 MW cannot carry 46 MW, so it is short in every grid outage, with fuel or without. The energy not served does move: 143 MWh a year with endless fuel, about 230 with D = 72 h, about 240 without delivery.

**The data centre templates burn gas.** Their rows above assume a tank. On a pipeline they have none, and nothing changes for them.

## Default delivery time

With the owner. Recommended: 72 h for a site with a grid connection; an off-grid site must enter it and reads "not checked" until then. The engine takes no default.

## Default tank of an off-grid site: proposal for FUEL-TANK-1

A tank for 24 h of the critical load is wrong off grid: there the gensets supply the whole site, all year.

**Rule:** the default tank holds the energy the gensets must supply in the D hours of the modelled time with the highest need: load less all other supply, at most the gensets' output, batteries not counted. D is the delivery time entered; without one, 72 h for this default only. Divide by the genset's efficiency for MWh of fuel. Staged sites: each period, the largest.

**Source:** BBK Band 13, p. 17: enough fuel for 72 h without a delivery. Marked "assumed".

**Why it is enough:** an order goes out at the first burn after a full tank and arrives D hours later, so a tank covers at most D hours. What the gensets put into batteries comes on top and is not in the rule.

Checked with the same simulation, D = 72 h:

| Site | Default tank (MWh of electricity) | Hours short a year, this tank | Endless fuel |
|---|---|---|---|
| Microgrid | 201 | 0.1 | 0.1 |
| Microgrid staged 2027 / 2030 / 2035 | 114 / 140 / 171 | 0 / 0 / 0 | 0 / 0 / 0 |

Sites with a grid connection keep FUEL-TANK-1's rule: critical load x the hours asked for.

Open: the owner decided FUEL-TANK-1 with a default that meets the template's own requirement. This rule gives the off-grid templates a larger one, so the FUEL-TANK-1 plan should name it.

## Condition for the change that first sets a tank (GK A2, 2026-12-30)

**No study may use a tank before the run-up mixes the points of the delivery cycle.** Every draw starts with a full tank at the same hour. Where the units on the tank run every day, and not only in outages, all draws are then at the same point of the cycle when counting starts: the counted day or week shows that one point, not the average. It matters with and without a battery. The error goes both ways.

Hand case: one day stands for the year (24 h, weight 364). Load 8 MW, 14 MW from 18:00 to 24:00; a grid of 10 MW that never fails; a genset of 8 MW, efficiency 0.4; 150 MWh of fuel.

| Delivery | Result today (h/yr) | The same year in order (h/yr) |
|---|---|---|
| 72 h | 0 | 363 |
| 96 h | 0 | 819 |

GK A2's further cases: grid out 1 % with a repair of 10 h gives 78 or 160 by seed against about 455; a week for the year gives 995 against 905.

**A repair that GK A2 tried:** the average over run-ups of n to n + 59 repeats gives 364 / 819 / 477 / 904 / 904 against 363 / 819 / 452 / 905 / 905. In one run: each draw keeps its tank full until a random repeat among the first M, with M repeats covering many deliveries and a random stream of its own, so that no outage path moves; the run-up is longer by M, and `most_repeats` includes M. Another way with the same result is fine.

**Done when:** the hand cases give 363 and 819 h/yr within 5 %, and a site whose genset runs only in outages stays within its range.

No result is wrong until then: nobody can enter a tank.
