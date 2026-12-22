<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 P4: load flow of the outage states in the reliability figure

Status: needs-info; plan goes to GK A2 again; waits for 05, P3 and GridSpine 02
Size: L, plan first
Review: GK A2, GK GridSpine, second pass
Blocked by: 05, `../../reliability-network/issues/02`, GridSpine 02; `03` for sites with switches

**Goal:** The final figure counts load lost because a line, cable or transformer is out, overloaded or out of its voltage band.

**Files:** `services/adequacy/network_states.py` (new).

## Conditions

1. Method and conditions I1 to I13: `../branch-outages.md`. N1 to N14: `../../reliability-network/handoff.md`; where they differ, I1 to I13 hold.
2. Equal units on one bus count as one kind, exactly, for the load flow only, common causes and maintenance included. They must be equal in all it reads: bus section, rating, own transformer, control, reactive limits, on or off, grid-forming role. Every unit keeps its own outage history. Batteries with different charge do not merge: the key holds each one's power (V1).
3. The full check runs from the cheapest set upwards until one passes. The run estimates its time first.
4. Faults beside the branches (second pass P4, decided):
   - **Busbar and switchgear:** a state that takes out everything on that section. Library value `mv_switchgear`, 0.0036 failures a year and 83 h (0.30 h/yr per breaker), marked assumed (REL-NET-DATA-1). Each one is counted in one place only, as condition 5.
   - **Breaker that fails to open:** a named line "not counted", with its size: about 0.015 h/yr for 19 branches at 0.02 failures a year (second pass, calculated).
   - **Planned branch outage:** a state when the user enters hours, else a named line.
5. Each physical branch is counted in one place only (N9), shown on a small network by hand.
6. Histories are drawn in steps, more where a branch has an effect.
7. Projects with an electrical model but no island data (ISLAND-DATA-2): every hour with the grid out raises the upper end of the range, never the mean. The page offers to enter the data. Entering them replaces the widening by judged states. Method (GK A2): a second series per draw, in which an hour counts as short if it is short or the grid is out; the upper end is that of this series. "Grid out" includes hours in which the site is cut off by its own connection. Energy: the load not already lost. Frequency: one event per outage. The hybrid plant's export goal needs no widening, since with its connection out it exports nothing; a load goal there does.
8. Groups: by which branches have at least one outage hour in the simulated year. None; exactly branch i; exactly branches i and j; three or more, drawn as one group, never counted as whole lost years (V6). Every history falls into exactly one. A branch that fails twice stays in its own group, and so does one already out when the year starts. The outages of a group need not overlap.
11. **Open: may a battery discharge against an overload** when a branch is out? The check table of `../branch-outages.md` ("Two branches of 6 MW in parallel") lets it, `../../reliability-network/issues/02`, condition 8 and its definitions do not. For one outage a year of 6 h the network share is 2.01 or 11.40 h/yr (second pass (13), exact chain). GK A2 (9): the owner's rule covers it in substance, but the card did not name a battery that stands by, so the owner confirms. Choices: "No, show it separately (Recommended)", since relief needs an automatic control that no input states today; "Yes, where the project states such a control", with its own chance to fail; "Yes, always". In every case a battery in a section that is cut off completely does replace missing power, within its power and energy. If no: run the check table's rows for two branches (6 MW in parallel, and 10 times the rate) again with the battery held. GK GridSpine's answer is still to come. Until then nothing is built on either.
9. Precision is set for the total, not per branch: ± 0.2 h/yr each is about ± 0.9 for 19 that matter (V11).
10. The plan counts load flows, time and memory again, with load cuts and each branch's own repair time (1,178.5 h for large transformers), and runs one full design (V10).

## Tests, each with a mutant that fails it

- Two generators, two batteries, three branches against the exact chain.
- RBTS with sourced data; limits switched off turns the test red.
- Ten branches, one rare and critical: found or at the upper end.
- A project without a campus file gives byte-identical figures.
- The concentrator without island data: the mean of the first series unchanged; the mean of the second higher by exactly the grid-out hours that were not short before; a goal between the lower end of the first and the upper end of the second reads "not decided".
- Run time and memory: 19 branches, one full year, one staged project, cuts included.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | works; grid-out hours by island load flow |
| Data centre, staged | works, per period |
| Microgrid | works, island in every hour |
| Microgrid, staged | works, per period |
| Hybrid plant | works for export; no transformer in the draft |
| Hydrogen | works once the island loop settles |
| Hydrogen, staged | as single, per period |
| Ammonia, staged | no island data: range widened |
| Concentrator, staged | no island data: range widened |

## Additions of GK GridSpine (7), network side agreed

- **N18.** The hybrid plant's states are judged by export not delivered; its import and export links are one branch with one outage. Issue 24 first, or a lost connection counts as carried by the second cable.
- **N19.** Hydrogen, ammonia, concentrator: the one connection is a Link in the simulation and a transformer in the campus file. The test that it counts once also runs on one of these sites.
- **Projects without island data:** the owner chose this gatekeeper's reading (ISLAND-DATA-2), condition 7.
