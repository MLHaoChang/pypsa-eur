<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2 Load flow and faults

Started 2026-12-22 on master 0f35efbb. "Checked" means that something other than the engine gave the same number.

## Findings

| # | Finding | Rank |
|---|---|---|
| [E2-01](issues/e2-01-ieee14-template-impedances-read-as-ohms.md) | The IEEE 14-bus template loses 0.03 MW where the case loses 6.8 MW | A |
| [E2-02](issues/e2-02-ac-losses-count-hours-without-a-solution.md) | The AC loss totals include hours whose power flow found no solution | A |
| [E2-03](issues/e2-03-ac-power-flow-fails-on-a-bus-without-a-generator.md) | The AC power flow fails with "None" on the data-centre, hydrogen and microgrid templates | C |
| [E2-04](issues/e2-04-ieee39-template-ac-power-flow-never-converges.md) | The AC power flow finds no solution in any hour of the IEEE 39-bus template | C |
| [E2-05](issues/e2-05-ac-power-flow-serves-load-the-optimisation-did-not.md) | The AC power flow serves load that the optimisation left unserved | B |
| [E2-06](issues/e2-06-fault-levels-leave-out-motors.md) | Fault levels leave out motors and do not say so | A |
| [E2-07](issues/e2-07-minimum-fault-current-at-80-degrees.md) | The minimum fault current takes cables at 80 °C, the cable check at 250 °C | B |
| [E2-08](issues/e2-08-low-voltage-factor-edition-and-1-kv.md) | The low-voltage factor names no edition, and two parts disagree at 1 kV | D |
| [E2-09](issues/e2-09-outage-screens-judge-one-end-of-a-branch.md) | The outage screens look at one end of each branch, and pass an overloaded transformer | A |
| [E2-10](issues/e2-10-purchased-cable-fails-the-equipment-schedule.md) | The investment buys cables that the equipment schedule rejects | B |
| [E2-11](issues/e2-11-connection-check-skips-outages-without-a-solution.md) | The connection check passes without naming outages that have no solution | A |
| [E2-12](issues/e2-12-bus-voltage-card-counts-hours-without-a-solution.md) | The voltage figures of a bus count hours whose power flow found no solution | A |
| [E2-13](issues/e2-13-island-relay-check-adds-currents-that-cannot-flow-together.md) | The island relay check adds fault currents that cannot flow together, and says a relay sees the fault | A |

Known, not repeated: the chosen slack bus is ignored and a grown transformer keeps its old impedance (GridSpine coherence 11); an hour or outage without a solution read as a pass (#3118, #3125); capacitor banks and reactors missing from the PSS/E file (GC-01k: with a 16 Mvar bank the voltages differ by up to 0.029 pu); five decimals and one reactance for every machine in it (GridSpine coherence 14); the study's reactive setpoints missing from every pack (06); generators written to PowerFactory as converters (07).

## 1. AC power flow (`ac_pf_service.py`)

| Figure | Unit | Where | Recomputed with | Result |
|---|---|---|---|---|
| Bus voltage and angle, PQ, PV and slack buses | pu, rad | `buses_t.v_mag_pu`, `v_ang` | IEEE 14 bus: published bus table and an own Newton solver | equal: 2e-8 pu, 2e-6° against the own solver; 0.0013 pu, 0.017° against the rounded table |
| Active and reactive flow at both ends of 20 branches | MW, Mvar | `lines_t`, `transformers_t` p0, p1, q0, q1 | same | equal, 1.4e-5 MVA |
| Slack power and losses | MW | `generators_t.p` | same | 232.39 and 13.39 MW, equal to the published case |
| Generator reactive power | Mvar | `generators_t.q` | same | equal, five machines |
| Tap on either side, pi and T model, magnetising branch, phase shift 0, 30, -150° | pu | `transformers_t` | admittance matrix by hand, Gauss-Seidel | equal in 12 of 12, 4e-14 pu |
| Storage unit, store, shunt, second island with the same branch types | MW | `*_t.p` | power balance by hand | equal |
| Generator reactive limits | Mvar | none | - | not applied: PyPSA's flow has no limits, and the app states none (to be judged with the voltage figures) |
| Losses total and share | MWh, % | `results/losses.py` | sum by hand | equal when every hour converges; otherwise E2-02 |

## 2. Fault levels (`campus_sc.py`, `island_sc.py`, `island_sc_seq.py`, `shortcircuit.py`)

Recomputed with an own IEC 60909-0 calculation in ohm (numpy, no pandapower): factor c, K_T, K_G, grid feeder, cable temperature, converters as current sources, peak factor by the equivalent frequency.

| Figure | Unit | Where | Case | Result |
|---|---|---|---|---|
| Ik'' max, three-phase | kA | `campus_fault_levels` | 3 buses, 50 and 60 Hz; grid alone, with a genset, with genset, battery and PV | equal, 4 decimals, 18 of 18 |
| Peak ip | kA | same | same | equal, 18 of 18 |
| Ik'' min, three-phase | kA | same | same; converters are left out on purpose, as the standard does | equal at 80 °C; the temperature is E2-07 |
| Ik'' max and min, one-phase to earth and two-phase | kA | `unbalanced_fault_levels` | grid alone, Dyn transformers earthed at 20 kV: PCC, 20 kV bus, end of cable | max equal in 6 of 6; min not recomputed |
| Ik'' and S_k'' max and min on the 39-bus case | kA, MVA | `fault_levels` | all 39 buses, 10 machines, 3 converters | min equal (6e-15); max within 1.6e-4, from adding the converter currents by angle |
| Rated peak factor 2.5 (50 Hz), 2.6 (60 Hz) | - | `PEAK_FACTOR` | IEC 62271-1, time constant 45 ms: from memory, no text here | not checked against the text |
| Thermal current Ith, m | kA | `campus_ratings.dc_factor_m` | integral of the decaying DC part by hand | same expression |
| Breaking current Ib | kA | `switchgear_duty` | mu = 1 is assumed and shown as assumed | on the safe side |
| Motors | kA | none | - | left out: E2-06 |
| Island, three-phase, maximum | kA | `island_fault_levels` | genset and battery, 0 to 10 km of cable | equal, 3 decimals |
| Island, three-phase, minimum | kA | `island_fault_levels` | same | right with gensets alone; too high with a converter: E2-13 |
| Island, three-phase, minimum, sequence solver | kA | `unbalanced_fault_levels` | 1 to 4 gensets, with and without a battery | equal |
| Phase relay currents and verdict | kA | `relay_check` | same | right with one source, else E2-13 |
| Decay factor mu | - | `island_sc.mu` | the four formulas of IEC 60909-0, from memory; the code marks them as assumed | same |
| lambda | - | `island_sc.lam` | first pass, stated as assumed | read, not recomputed |
| Earth-fault relays | kA | `earth_fault_relay_check` | uses the sequence solver with every source | read, not recomputed |

## 3. Outages (`contingency.py`, `lodf.py`, `planning_criteria.py`)

Recomputed with an own Newton solver and an own DC model in numpy, each outage on a grid built without the branch.

| Figure | Unit | Where | Case | Result |
|---|---|---|---|---|
| Worst loading, lowest and highest voltage per outage | %, pu | `screen_n1` | 39-bus case, all 46 branches at 0.9, 1.0 and 1.05 of the load | equal, 3.5e-12 |
| Same, one unit out | %, pu | `screen_n1` | 13 units | equal, 3.3e-10; the one without a solution has none in either |
| Outages that cut the grid in two | - | `islanded` | 11 of 46 single, 473 of 1035 double | equal, every one |
| Outage factors: flows after one and two outages | MW | `n1_dc_flows`, `n2_dc_flows` | all 35 and all 562 connected | equal, 1e-10 MW |
| Loading against the rating | % | `branch_loading_pct` | the other end of each branch | E2-09 |
| Remedial walk, redispatch, angle limit, voltage bands | - | `screen_planning` | - | read, not recomputed |

## 4. Campus load flow (`campus_flow.py`, `campus_reactive.py`)

Recomputed with the same own solver: two transformers with their magnetising branch at the middle of the T model, cable with its charging. Three hours: heavy load, genset with a charging battery, export.

| Figure | Unit | Where | Result |
|---|---|---|---|
| Exchange at the connection, voltages, losses | MW, Mvar, pu | `solve_cases` | equal, 2e-12; one transformer out: 1e-9 |
| Transformer power and loading, cable current | MVA, %, kA | same | equal, 1.5e-9 |
| Reactive exchange before and after correction, Q of the converters | Mvar | `reactive_need` | equal in six cases, three decimals; within 0.01 Mvar of the band edge, the stated tolerance |

## 5. Round trips to PSS/E and PowerFactory and back

Written by the app's writer, read by the app's reader, solved with PyPSA, compared with pandapower on the original.

| Case | PSS/E: voltage, angle | PowerFactory: voltage, angle |
|---|---|---|
| Campus | 1.3e-4 pu, 0.003° (rounding: GridSpine coherence 14) | 2e-16 pu |
| Campus, tap -3 on the high-voltage side | 1.3e-4 pu | 1e-15 pu |
| Campus, transformer clock 11 | 1.3e-4 pu | 8e-11 pu |
| Campus, bank with two steps in | **0.029 pu** (GC-01k) | 9e-16 pu |
| 39-bus case | 8.5e-11 pu | refused by name: the grid has no fault level |

Number of lines and transformers, total load and generation are equal in every case. Not compared yet: ratings, fault-level data and names, element by element.
