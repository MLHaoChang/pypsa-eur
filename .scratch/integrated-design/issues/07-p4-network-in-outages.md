<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 P4: load flow of the outage states in the reliability figure

Status: needs-info; plan goes to GK A2 again; waits for 05, P3 and GridSpine 02
Size: L, plan first
Review: GK A2, GK GridSpine, second pass
Blocked by: 05, 37 (board layout), `../../reliability-network/issues/02`, GridSpine 02; `03` for sites with switches

**Goal:** The final figure counts load lost because a line, cable or transformer is out, overloaded or out of its voltage band.

**Files:** `services/adequacy/network_states.py` (new).

## Conditions

1. Method and conditions I1 to I13: `../branch-outages.md`. N1 to N14: `../../reliability-network/handoff.md`; where they differ, I1 to I13 hold.
2. Equal units on one bus count as one kind, exactly, for the load flow only, common causes and maintenance included. They must be equal in all it reads: bus section, rating, own transformer, control, reactive limits, on or off, grid-forming role. Every unit keeps its own outage history. Batteries with different charge do not merge: the key holds each one's power (V1).
3. The full check runs from the cheapest set upwards until one passes. The run estimates its time first.
4. Faults beside the branches (second pass P4, decided):
   - **Published values for the bus, per connected breaker or switch,** as reported in M.H.J. Bollen, TU Eindhoven report 93-E-276 (1993), read on 22 December: IEEE Gold Book 1991, insulated, 600 to 15,000 V, one failure in 885 years, 28 to 261 h; bare above 600 V, one in 521 years, 17.3 to 36 h (p. 120). O'Donnell 1979: insulated above 600 V one in 890 years (650 to 1,450), repair around the clock 87 h on average, in normal hours 430 h (p. 121). Kloeppel 1990: closed, air-insulated bus 0.05 x the breaker's failure rate x number of breakers (p. 120). **GK A2 takes O'Donnell's 890 years and 87 h, 0.098 h/yr per connection;** the row says "above 600 V" without an upper limit. In normal hours it is 0.48. Whole busbars: 90, 125 and 1,800 years (p. 122). A short circuit in a breaker: one in 1,000 to 5,000 years (p. 43), 5.2 h with a spare (p. 23), as read by GK A2. The breaker row's 0.30 stays for a breaker that alone feeds a load.
   - **A board in two sections with a coupler** takes part of the line away, more when the loads are fed from both sections; the rule and the figures are in issue 37. Show it to the user as a measure when the line decides, and offer it as a unit (issue 06).
   - **Busbar and switchgear:** a state that takes out everything on that section. Library value `mv_switchgear`, 0.0036 failures a year and 83 h (0.30 h/yr per breaker), marked assumed (REL-NET-DATA-1). The value is per breaker: count the breakers of each section from the campus file. Four whose fault takes out the whole board add about 1.2 h/yr (calculated). The spec's example counts one per switchgear. Each one is counted in one place only, as condition 5.
   - **Breaker that fails to open:** a named line "not counted", with its size: about 0.015 h/yr for 19 branches at 0.02 failures a year: 19 x 0.02 x 0.01 x 4 h. Both inputs are the app's own library values, engineering judgement, marked assumed (`services/adequacy/bop.py`: `PROTECTION_FAIL_TO_TRIP_PROB`, `protection_restore`). Published for the chance: 0.26 % per demand on average, 1.0 % at the 95 % point, for breakers of 4.16 and 6.9 kV in US nuclear plants, open and close together (INL/EXT-21-65055, November 2021, Table 95). So 1 % is at the high end of that source. No published source for the 4 h. Calculate it with the site's own branches; do not quote 0.015 for every site.
   - **Planned branch outage:** a state when the user enters hours, else a named line.
5. Each physical branch is counted in one place only (N9), shown on a small network by hand.
6. Histories are drawn in steps, more where a branch has an effect.
7. Projects with an electrical model but no island data (ISLAND-DATA-2): every hour with the grid out raises the upper end of the range, never the mean. The page offers to enter the data. Entering them replaces the widening by judged states. Method (GK A2): a second series per draw, in which an hour counts as short if it is short or the grid is out; the upper end is that of this series. "Grid out" includes hours in which the site is cut off by its own connection. Energy: the load not already lost. Frequency: one event per outage. The hybrid plant's export goal needs no widening, since with its connection out it exports nothing; a load goal there does.
8. Groups: by which branches have at least one outage hour in the simulated year. None; exactly branch i; exactly branches i and j; three or more, drawn as one group, never counted as whole lost years (V6). Every history falls into exactly one. A branch that fails twice stays in its own group, and so does one already out when the year starts. The outages of a group need not overlap.
9. Precision is set for the total, not per branch: ± 0.2 h/yr each is about ± 0.9 for 19 that matter (V11).
10. The plan counts load flows, time and memory again, with load cuts and each branch's own repair time (1,178.5 h for large transformers), and runs one full design (V10).
11. **A battery against an overload (BATTERY-RELIEF-1, owner, 22 December).** When a branch is out and the remaining one is overloaded, a battery helps only where the project states an automatic control that starts it within seconds, with its own chance to fail. Otherwise it is held, and the figure with its help stands beside the result. For one outage a year of 6 h that is 2.01 or 11.40 h/yr (second pass (13), exact chain). In both cases:
    - A battery in a section that is cut off completely replaces missing power there, within its power and energy.
    - A battery that charges through the overloaded branch stops charging first. No load is cut to charge a battery.
    - The check table keeps its battery-helps rows as a check of the method, and gets the same rows (6 MW in parallel, and 10 times the rate) with the battery held.

    With a stated control (GK GridSpine (8), a to h): per battery the branches it protects, its response time and its own chance to fail, each with a source; a failed control gives no relief; no default "yes"; a design that needs the control lists it as a requirement; the response time is compared with what the branch or its relay allows, else "not checked"; only a battery on the load side helps, within its power and that hour's energy, and AC load flow confirms the state; the lower charge carries on and the state key holds the new power; an empty battery means a cut from that hour on. The same connection drawn as import Links or as transformers follows one rule (BATTERY-RELIEF-2, owner): issue 31 brings it to the simulation and carries the record of the stated control; this issue reads both. Tests: 2.01 with the control and 11.40 without; a battery on the wrong side changes nothing; one connection drawn both ways gives one result.

12. **Counting outages (GK A2 (12)):** a period that starts from the long-run share of outages gives the right hours but too many outages once a repair is long against the period. Where the plan counts events, it follows issue 04, condition 5.

13. **Loss of one board section is a case of its own** (from issue 37, 23 December; to be reviewed with the plan by GK A2 and GK GridSpine). Overloads in the remaining section are checked nowhere else.
    - **State:** the section, its units and the loads fed only from it are out, the coupler is open. The other section carries the loads that have a second feeder.
    - **Checked:** transformers, cables and feeders of the remaining section against their ratings, and its voltages. Each second feeder must carry its load in full.
    - **Two more cases:** a fault of the coupler takes out both sections. With the coupler closed and one infeed out, the coupler's current stays under its rating.
    - **Input:** `Layout` in `services/adequacy/board_faults.py` (`claude/board-two-sections`): `on(section)` is what is lost, `served((section,))` the loads that stay. Not worked out a second time here.
    - **Never twice:** as soon as the section loss is a state here, it replaces the board's line in the hours for that section (issue 37, condition 5). The rates stay those of issue 01, condition 12: 890 years in the mean, 650 at the upper end; the plan says how both enter.
    - **Not here:** the first seconds after the fault. The island frequency check does them (step 7 of `issue-37-plan.md`, same branch).

## Tests, each with a mutant that fails it

- Two generators, two batteries, three branches against the exact chain.
- RBTS without limits meets the published 0.94752 %, 0.94739 % and 0.11676 MW. Limits: the four-bus case of #3130, 145.40 h/yr with limits and 65.49 without, plus RBTS with the source's ratings, 0.97634 %, marked as calculated (GK A2 (14), confirmed by a second method: no published figure tests the limits).
- Two sections, one lost: a second feeder rated below its load is found as overloaded; the mutant leaves the coupler closed or checks only the healthy network. The board's line and the state never both count.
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
