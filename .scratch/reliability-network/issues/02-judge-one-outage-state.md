<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 Judge one outage state, and the smallest cut (slices S2 and S3)

Status: needs-info
Size: M each
Review: S2: GK GridSpine, second pass. S3: also GK A2. No UX or Security.
Waits for: E4-01 to E4-04 on master (no engine code before that). S4 also waits for GridSpine 02.

Plan: `../spec.md`, sections 3, 5 and 7. Where the conditions below differ from the spec, the conditions hold; the spec text is not yet changed.

## Comments

GK GridSpine (5), 22 December: PLAN GO for S2 and S3 (network side) @1997e0e2b6, with conditions. It read the engine code and ran it on the data centre, hydrogen hub and microgrid templates; it did not run the prototype.

### Answers

1. AC for every distinct state: agreed, no linear filter. One solve took about 0.03 s. Call a single solve, not `solve_cases`, which runs its own N-1 cases. Branches in the drafts: data centre 2, hub 1, microgrid 2; a user's campus may have many more.
2. Reactive power is held at the setpoints of the same hour before the outage, clamped to what each unit's P leaves it. On-load taps do act (`campus_taps`, C15). Use the study's path for every hour: `Taps.settle` where taps are active, else `reactive_need(residual=False)`; never the default `residual=True`, which adds a fictitious source. Inverters re-dispatching Q is a remedial action (S6).
3. Dispatch order: right as a rule for the missing power, also for a self-supplying site. Conditions 5 to 8 apply.
4. Island without a grid-forming source: agreed, with condition 3.
5. 100 % of rating: agreed. `voltage_bands` only with the grid connected; see condition 9.
6. Campus file as the only source: agreed. S2 and S3 can go ahead; S4 does not land before GridSpine 02.
7. Cable and termination rows in `BOP_LIBRARY`: agreed, marked assumed, each citing a public source with its table. Cable rate = per km x length; two terminations per circuit; a drafted length is a second, named assumption.

### Conditions, S2

1. A dead bus is never a pass. Measured with SITE_TRANSFO out: the load flow converges, the IT bus voltage is NaN, `campus_taps.excursion` returns 0.0, the worst loading is 7.8 %, and 8.4 of 44.4 MW is served. Find dead sections from the graph first; any NaN left in a voltage or loading is not judged. Test this case. Agreed with the switches builder (3): it fixes the voltage check for a bus without supply in its slice 2b. A PR that makes such a bus reachable earlier brings that fix itself.
2. A section cut off from the grid: no source, its load is lost; only a battery, also lost, with no ride-through credit, and the ledger says so; other sources, `island_flow`, or not judged without island data. The remaining network is still solved: its voltages can rise.
3. `island_flow` answers `viable=False` for everything, with a text. Add a structured reason; never parse the text. No convergence or loops not settled: not judged. No reference: all load lost only if every running source has island data; if one has none, not judged. Every reference at its limit: short of power, a cut, not all load. Overload or voltage: not acceptable. Existing outputs stay byte-identical.
4. Always pass `online`. With `online=None`, `_role` makes a failed unit with status 0 a reference at P0 = 0, and it carries load. Test a failed grid-forming unit. Island with branches out: remove dead sections first, or their NaN reads as "voltage out of band".
5. A failed unit takes out every campus unit it stands for (`units_by_pypsa_name`; a layout splits one element over several). The prototype's `idof` keeps only one. A simulated unit without a campus counterpart makes the state not judged, by name.
6. Units rise to what is available in that hour (PV, wind, derating), not to their rating. The state uses the same units and import capacity per hour and period as the simulation. If a unit the simulation counts cannot start in time, the shortfall has its own cause, "start time", never "network".
7. The grid is the slack, so it hides any shortfall. After the load flow, check the exchange at the connection point against the limit, losses included. Hours over the limit only by losses are their own cause; measure their share on the three templates and bring it to GK GridSpine before they count.
8. A grid-forming battery is a reference and takes what the island asks. Its output stays within the power the simulation gave it, plus losses; beyond that the state is short of power.
9. Island voltage uses the island band (`IslandSettings.v_band`), as the island study does. Test a voltage between the two bands. A series capacitor has no rating (loading NaN): named as not judged, but it does not fail the state.
10. The state with nothing out is judged first. If it does not hold, the result says so on its own line: every hour is affected, and it is not an outage problem.
11. At a selected hour with nothing out, the flows equal the campus study's exactly. The two-transformer case by hand is judged with taps held and with taps active.

### Conditions, S3

12. `campus_milp.sensitivities` cannot give the cut: every column is per Mvar at one bus, none per MW, and `pcc_q` reads one reference bus, while an island has several with distributed slack. Extend the Jacobian step to dP + j dQ at each load's power factor and to distributed slack, with today's outputs byte-identical, checked against a finite difference of the AC flow, connected and islanded.
13. A limit that a converged AC load flow shows broken is never "not judged". If 5 rounds find no confirmed cut (overvoltage at light load, for example), the state stays not acceptable, "MW to cut not found": the hour counts in LOLE at both ends, its energy only at the upper end.
14. The confirmed cut has a stated tolerance, tested on both sides. The result names whether loads are cut continuously or by feeder.
15. The published RBTS figures let the units re-dispatch. Give the cut a re-dispatch switch, off in the study and on in the benchmark, and say so in the test.

### For the owner

Answered since: re-dispatch does not count and is shown separately (REL-NET-REDISPATCH-1). Six of nine templates ship island data and the app uses them; hybrid plant, ammonia and concentrator do not. Without island data the grid-out hours raise the upper end (ISLAND-DATA-2, issue 07 of the integrated design). A battery against an overload: only with a stated control (BATTERY-RELIEF-1), same issue, condition 11. The original text:

- Does re-dispatching running units to relieve an overload count as normal operation or as a remedial action? GK GridSpine recommends remedial: off in the base figure, shown on request.
- For owner answer 2: none of the three drafted templates GK GridSpine ran has island data, so every grid-out hour there is not judged and widens the upper end. Give that share per template.

GK GridSpine (5), addition, 22 December: which definition LOLE uses. Default until the owner answers the re-dispatch question.

- Units rise only to replace missing power, in the plan's order. That is part of the state, and LOLE uses it.
- Moving running units to relieve an overload or a voltage is not. Such a state is not acceptable and counts in LOLE and EENS with its smallest cut, found without re-dispatch.
- When load is cut, generation comes down by the same amount in the reverse of the plan's order: battery, started units, running units, then the grid. The result states this rule.
- The figure with re-dispatch may be shown beside it on request (S6), never in its place.
- It is the one switch of condition 15; the result stores which setting was used.
