<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Branch outages inside the simulation: method for S4 (package P4)

GK A2 (7): GO in principle on 22 December 2026, with I1 to I13 below. It replaces section 1 and section 6 of `../reliability-network/spec.md`, N10, and the second pass's P3.

## Method

1. Simulate as today, with no branch out.
2. Draw whole-year outage histories of the branches, in groups. The probability of each group is computed exactly.
3. Dispatch every history again hour by hour, battery included, on the same unit draw.
4. Result = mean of step 1 + sum over the groups of probability x mean difference to the same unit draw.
5. What is not drawn or not judged goes to the upper end.

## Check (`repro/branch_events.py`, run)

One genset, a 10 MW / 40 MWh battery, a 10 MW load, 8,760 h, against the full Markov chain. Network share of LOLE in h/yr:

| Case | Exact | Added afterwards (old plan) | Inside |
|---|---|---|---|
| Genset behind one branch, 336 h repair | 1.963 | 1.976 | 2.018 ± 0.097 |
| Two branches of 6 MW in parallel | 3.854 | 3.952 | 3.960 ± 0.195 |
| Battery behind a branch | 0.0071 | 0.0082 | 0.0076 ± 0.0008 |
| Two branches, 10 times the rate, 2,000 h repair | 230.2 | 230.4 | 227.3 ± 9.7 |
| Outages of 6 h, one a year | 2.834 | **5.693** | 2.838 ± 0.100 |
| A branch out leaves nothing to recharge with | 2.951 | **0.000** | 2.928 ± 0.129 |

**Limits:** one genset, one battery, at most two branches, no load flow in the loop, groups by number of outages only (I1 asks for more).

## Measured (`repro/campus_times.py`, one core, one week of hours, 500 draws)

| Campus | Result |
|---|---|
| Data centre as drafted, with its shipped island data | 145 of 145 grid-out states answered, all short of power; 79 ms each |
| The same with 10 MW more gensets | 143 grid-out states: 114 hold, 28 short of power, 1 at the limit of its sources |
| Data centre with 5 deployment units and a core: 19 branches | 1,509 grid-connected states x 191 branch states with up to two out = 288,219 pairs; 34 ms per load flow, so about 2.7 h on one core (calculated) |
| Microgrid, an island in every hour | 388 of 926 states run: all hold; 8 of them short of power; 116 ms each |
| Hydrogen hub | 58 of 78 grid-out states run: 24 did not settle, 0.8 s each. Cause found by GK GridSpine, see the hand-off |

- **N13 is answered for six templates.** The app drafts with the project's `island_config.json`, and six of nine templates ship one. Hybrid plant, ammonia and concentrator do not. The owner question shrinks to projects without island data.
- **Every single branch outage on these campuses leaves a dead bus.** They are radial, so the graph gives the lost load, and the load flow judges what is left.
- **Faster load flow:** on a pandapower test network of similar size, reusing the matrices took 5.8 ms against 33 ms. Not tried on a campus.
- **Not measured:** a full year, the battery power in the key, cuts, a staged project. The 24 h claim is therefore still open (P2, I6).

## GK A2's conditions

- **I1.** Group by which branch is out, not only by how many: one group per branch with one out; per pair with two out, or a grouping shown to miss no pair that matters; three or more are drawn or go to the upper end. Its test (ten branches, nine harmless at 0.1 a year and 24 h, one that cuts all supply at 0.0005 a year and 336 h, true share 0.168 h/yr) goes into the suite.
- **I2.** A group in which no draw shows an effect is not zero. It gets its own upper value; one function owns the sum. The run converges only when every group has converged or is bounded.
- **I3.** The range comes from per-draw totals: base plus the sum of probability x difference for the same unit draw. The script adds the variances as if independent. Differences below zero are kept.
- **I4.** The part with no branch out has its own convergence and its own rule for "no shortfall seen".
- **I5.** The load flow acts inside the hour. A line limit changes the battery's charge for the next hour. S5 is settled only if charging hours are judged too; else the result names it.
- **I6.** Exact battery power in the key. Measure on a campus with at least 8 branches and up to two out, the data centre and a staged project. 24 h is for the whole chain.
- **I7.** "Cannot matter" is relative to the user's goal, summed over all skipped groups, always in the upper end. Energy: full load. Outage frequency needs its own bound.
- **I8.** Periods, weights of representative weeks, steps other than 1 h; probabilities on the simulated hours with the units' own transition function. Test one week against the full year.
- **I9.** Every index from the same draws. Percentiles and the heaviest year from the weighted mixture, never from I3's totals.
- **I10.** A common-cause group of branches, and a switch out of service, are elements of their own. A failure already in a unit's rate is not drawn again. A planned branch outage gets a state or is named.
- **I11.** Each branch has its own random stream, by name. The same design twice ties exactly.
- **I12.** Check with at least two gensets, two batteries and three branches against the exact chain. RBTS as N11. Mutants for the group weights, the pairing and the "three or more" group.
- **I13.** A table per shipped template; no template name in the engine.
