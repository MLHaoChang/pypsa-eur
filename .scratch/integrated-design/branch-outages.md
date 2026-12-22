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

**One rule changed since:** the row "Two branches of 6 MW in parallel" lets the battery cover what the remaining branch cannot carry. That needs a stated control (BATTERY-RELIEF-1). P4 adds the same row, and the one with 10 times the rate, with the battery held (issue 07, condition 11).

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

### A full year, exact battery power, 19 branches (I6, P2)

`repro/year_states.py` counts the distinct load flows, `repro/lf_speed.py` times one. 2,000 draws of 8,760 hours; the template's week is repeated, but every hour of the year counts as its own. 400 histories per single branch, 40 per pair (the pairs' count is from the run with 40).

| Site | No branch out | One out | Two out | Together |
|---|---|---|---|---|
| Data centre, 6 gensets, 2 batteries | 45,081 | 343,712 | about 90,000 | about 480,000 |
| Microgrid, 3 diesels, 4 batteries | 41,096 | 327,795 | about 90,000 | about 460,000 |

- **Equal units on one bus count as one kind** (how many are out, not which). That is exact for the load flow (conditions in issue 07) and cuts the first column from 188,515 to 45,081. Units of one kind on different buses must stay apart.
- **The battery power hardly matters** where shortfall is rare: 45,081 against 44,809 states without it. On the lean microgrid 41,096 against 28,170.
- **Time of one load flow:** grid connected 24 ms (20.6 solving, 3.4 setting the hour); island 116 ms (measured earlier on the microgrid). Starting from the last result fails in 54 of 60 states once branches change, and lightsim2grid through pandapower gives the same result in 26 ms. No faster way found.

| One design, one period | One core | Four cores |
|---|---|---|
| Grid connected | 3.2 h | 0.8 h |
| Island in every hour | 14.8 h | 3.7 h |

(Times calculated from count and time per solve, not run.) **What follows:**

- **The full check of one design fits into 24 h on four cores for every site type,** three periods of an island included (about 11 h).
- **The full check of many candidates does not.** An island with three periods has time for two designs. So the search without load flow sorts all sets, and the full check runs from the cheapest upwards until one passes, as decision 4 of `packages.md` says. The run estimates its time first and says how many designs fit.
- 400 histories leave about ± 0.2 h/yr for a branch whose failure cuts all load (calculated: 0.0062 a year, 336 h). A branch without effect needs far fewer: draw in steps, by effect.
- **The three shipped campuses measured have 1 or 2 branches,** so they are far below this.
- **Longer repair, 1,178.5 h instead of 336** (large transformers; run with 800 draws, 400 histories, same data centre, outages cut off at the end of the year): 24,100 instead of 19,900 load flows per single branch, and four times as many for a pair of two such transformers. So the count grows with the number of large transformers. P4 counts again with each branch's own data.
- **Not in these figures:** the smallest load cut (S3), a real year of weather, a battery path that differs because a branch is out, memory. P4 measures them in its PR.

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
