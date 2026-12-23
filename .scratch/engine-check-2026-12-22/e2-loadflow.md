<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2 Load flow and faults

Started 2026-12-22 on master 0f35efbb. "Checked" means that something other than the engine gave the same number.

## Findings

| # | Finding | Rank | Where it stands, 2026-12-23 |
|---|---|---|---|
| [E2-01](issues/e2-01-ieee14-template-impedances-read-as-ohms.md) | The IEEE 14-bus template loses 0.03 MW where the case loses 6.8 MW | A | #3160 (open) |
| [E2-02](issues/e2-02-ac-losses-count-hours-without-a-solution.md) | The AC loss totals include hours whose power flow found no solution | A | #3152 (open) |
| [E2-03](issues/e2-03-ac-power-flow-fails-on-a-bus-without-a-generator.md) | The AC power flow fails with "None" on the data-centre, hydrogen and microgrid templates | C | #3152 (open) |
| [E2-04](issues/e2-04-ieee39-template-ac-power-flow-never-converges.md) | The AC power flow finds no solution in any hour of the IEEE 39-bus template | C | #3160 (open) |
| [E2-05](issues/e2-05-ac-power-flow-serves-load-the-optimisation-did-not.md) | The AC power flow serves load that the optimisation left unserved | B | #3152 (open) |
| [E2-06](issues/e2-06-fault-levels-leave-out-motors.md) | Fault levels leave out motors and do not say so | A | #3238 (open), MOTOR-RANGE-1 and 2 |
| [E2-07](issues/e2-07-minimum-fault-current-at-80-degrees.md) | The minimum fault current takes cables at 80 °C, the cable check at 250 °C | B | #3204 (open), CABLE-TEMP-1 |
| [E2-08](issues/e2-08-low-voltage-factor-edition-and-1-kv.md) | The low-voltage factor names no edition, and two parts disagree at 1 kV | B | 1 kV in #3204; the factor 0.90 has no PR |
| [E2-09](issues/e2-09-outage-screens-judge-one-end-of-a-branch.md) | The outage screens look at one end of each branch, and pass an overloaded transformer | A | #3140 (merged) |
| [E2-10](issues/e2-10-purchased-cable-fails-the-equipment-schedule.md) | The investment buys cables that the equipment schedule rejects | B | #3239 (open), CABLE-80-1 |
| [E2-11](issues/e2-11-connection-check-skips-outages-without-a-solution.md) | The connection check passes without naming outages that have no solution | A | #3140 (merged) |
| [E2-12](issues/e2-12-bus-voltage-card-counts-hours-without-a-solution.md) | The voltage figures of a bus count hours whose power flow found no solution | A | #3152 (open) |
| [E2-13](issues/e2-13-island-relay-check-adds-currents-that-cannot-flow-together.md) | The island relay check adds fault currents that cannot flow together, and says a relay sees the fault | A | #3142 (open) |
| [E2-14](issues/e2-14-loads-without-reactive-power.md) | The AC power flow takes loads without a reactive value as drawing none, and does not say so | B | decided (LOAD-PF-2), no PR yet |
| [E2-15](issues/e2-15-cable-and-switchgear-assumptions-cannot-be-changed.md) | The assumptions behind cable and switchgear ratings are shown but cannot be changed | C | part in #3239: the 80 % share; the rest has no PR |
| [E2-16](issues/e2-16-site-without-load-no-screen.md) | A site without a load gets no planning screen and no grid strength (fixed by #3120) | C | #3120 (open) |
| [E2-17](issues/e2-17-campus-ignores-a-stated-reactive-demand.md) | The campus study ignores a load's own reactive demand | B | no PR yet, goes with E2-14 |
| [E2-18](issues/e2-18-say-how-far-the-grid-holds-an-outage.md) | An outage without a solution does not say how far the grid holds | C | #3252 (open) |
| [E2-19](issues/e2-19-line-open-at-one-end-stops-the-outage-screen.md) | A line that is open at one end stops the outage screen | C | no PR |
| [E2-20](issues/e2-20-ac-capacity-drops-the-series-capacitor-note.md) | The AC connection capacity drops the note on series capacitors | B | no PR |
| [E2-21](issues/e2-21-load-flows-ignore-reactive-limits.md) | Load flows hold a voltage that the machines cannot hold, and do not say so | A | #3306 (screens, open); the AC power flow: no PR |
| [E2-22](issues/e2-22-a-solve-overwrites-two-typed-bus-fields.md) | A solve overwrites two bus fields that the user can type | B | no PR |
| [E2-23](issues/e2-23-two-typed-values-dropped-with-ok.md) | The API answers "saved" and drops two kinds of value | D | no PR |
| [E2-24](issues/e2-24-relay-on-a-transformer-has-no-side.md) | A relay on a transformer has no side, and its verdict can be wrong both ways | A | #3276 (open) |
| [E2-25](issues/e2-25-voltage-stability-never-releases-a-machine.md) | The voltage stability sweep keeps a machine at its reactive limit when it could hold its voltage again | A by the rule, small | no PR |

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
| Generator reactive limits | Mvar | none | - | not applied: PyPSA's flow has no limits; belongs to the reactive power of generating plants, which is being built |
| Losses total and share | MWh, % | `results/losses.py` | sum by hand | equal when every hour converges; otherwise E2-02 |

## 2. Fault levels (`campus_sc.py`, `island_sc.py`, `island_sc_seq.py`, `shortcircuit.py`)

Recomputed with an own IEC 60909-0 calculation in ohm (numpy, no pandapower): factor c, K_T, K_G, grid feeder, cable temperature, converters as current sources, peak factor by the equivalent frequency.

| Figure | Unit | Where | Case | Result |
|---|---|---|---|---|
| Ik'' max, three-phase | kA | `campus_fault_levels` | 3 buses, 50 and 60 Hz; grid alone, with a genset, with genset, battery and PV | equal, 4 decimals, 18 of 18 |
| Peak ip | kA | same | same | equal, 18 of 18 |
| Ik'' min, three-phase | kA | same | same; converters are left out on purpose, as the standard does | equal at 80 °C; the temperature is E2-07 |
| Ik'' max and min, one-phase to earth and two-phase | kA | `unbalanced_fault_levels` | grid alone, Dyn transformers earthed at 20 kV: PCC, 20 kV bus, end of cable | max equal in 6 of 6; max and min equal in 60 further cases (section below) |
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
| Earth-fault relays | kA | `earth_fault_relay_check` | 60 cases, five relays each, solved in the three phases | equal; on a transformer the side is not stated: E2-24 |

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

Number of lines and transformers, total load and generation are equal in every case. 

Element by element, for the campus with a tap, transformer clock 11 and a bank:

| Item | PSS/E | PowerFactory |
|---|---|---|
| Cable: rating, resistance, reactance | rating equal (41.57 MVA); five decimals (GridSpine coherence 14); no length, by the format's use here | equal, with length |
| Transformers: rating, tap ratio, clock, impedance | equal | equal, and the magnetising branch |
| Units: rating, active and reactive power | equal, 4 of 4 with the grid | equal, 4 of 4 |
| Load | equal | equal |
| Capacitor bank | missing (GC-01k) | equal |
| Names | lost: "BESS1" comes back as "Gen MV1 1" | kept |

## 6. Taps, purchases and their cost, connection and capacity

| Figure | Where | Recomputed with | Result |
|---|---|---|---|
| Tap position | `campus_taps.Taps.search` | every position from -8 to 8 tried, 3 loads, 3 starts | the best position in 9 of 9 |
| Yearly cost of each purchase | `annualised_cost` | present value summed year by year | equal, 2e-10 EUR |
| Capex, renewals and yearly cost per period | `campus_invest._cost` | 10 rows, 2 periods of 15 and 35 years, by hand | equal: 6,316,900 EUR and 568,578.73 EUR a year |
| Cheapest adequate choice | `select_assets` | an existing test already tries every combination with its own AC check | not repeated |
| Cable choice | `campus_invest`, `campus_ratings` | one against the other | E2-10 |
| Connection check, capacity | `connection.py`, `capacity.py` | outages and both ends looked at separately | E2-09, E2-11 |
| Grid strength SCR, ESCR, WSCR | `strength.py` | read against the definitions; fault level from section 2 | same definitions |

## 7. Nothing lost on the way

| Exchange | Sent against received | Verdict |
|---|---|---|
| Solved hour to campus load flow (`campus_hourly`) | data centre, microgrid, hydrogen hub templates, 48 hours each. Units plus exchange differ from zero by the links' own losses, exact to 2e-14 MW | complete. The load flow then replaces the links' losses by its own: the exchange differs by up to 0.23, 0.01 and 0.25 MW |
| Assets built at 0 MW, loads on another carrier | left out and named in `skipped` | complete |
| Optimisation with load shedding to AC power flow | shed load stays in the flow | E2-05 |
| AC power flow to losses, bus cards | hours without a solution counted | E2-02, E2-12 |
| AC power flow to the load flow summary | hours without a solution masked and counted | right |
| Load flow to outage screens, connection check, capacity | one end of each branch; outages without a solution not named | E2-09, E2-11 |
| Load flow and fault levels to cable and switchgear ratings | periods without a fault level flagged `partly_evaluated` | right |
| Investment to equipment schedule | different cable rules | E2-10 |
| Island fault levels to relays and to island strength | sums too high | E2-13 |
| Campus to PSS/E and PowerFactory | section 5 | GC-01k, GridSpine coherence 06, 07, 14 |
| Findings to a reinforced grid and later checks | GridSpine coherence 11 and #3118, #3125 | known |

## 8. Where each input comes from

"Shown" means beside the figure or in the schedule or file the user edits. "Project file" is the campus file, where every value carries its source.

| Input | Value | Where | Source | Shown? | Can be changed? |
|---|---|---|---|---|---|
| Reactive power of a load, AC power flow | 0 if missing | `ac_pf_service.py` | default without a source | **no** | per load; E2-14 |
| Power factor of a load, campus | 0.98 | `producers/campus.py` `LOAD_PF` | assumed | tagged | project file |
| Power factor of converters, gensets, transformer sizing | 0.95, 0.8, 0.95 | same | assumed | tagged | project file |
| Grid fault level at the connection, when missing | 10,000, 3,000, 300, 50 MVA by voltage | same, `TYPICAL_SK_MVA` | assumed, no citation | tagged | project file |
| Transformer impedance and losses | by size class | same, `_TRAFO_CLASS` | IEC 60076-5 table 1, from memory; losses typical | tagged | project file |
| Converter and genset fault data | 1.2; 0.15 and 0.07 | same | assumed | tagged | project file |
| Voltage factor c | 1.1, 1.0; 1.05, 0.95 | pandapower | IEC 60909-0, edition not named | no | no: E2-08 |
| Cable temperature, minimum fault current | 80 °C | `cable_r.py`, pandapower | default | no | no: E2-07 |
| Motors in the fault level | none | - | left out | **no** | no: E2-06 |
| Decay factor mu, peak factor 2.5 and 2.6 | formulas | `island_sc.py`, `campus_sc.py` | IEC 60909-0, IEC 62271-1, from memory | in the assumptions list | no |
| Sustained current of a genset with field forcing | 3 pu | `island_sc.py` | assumed, usual datasheet figure | in the assumptions list | per genset |
| Relay sensitivity | 1.5 | same | assumed | in the table (`s`) | island requirements |
| Cable derating, voltage drop, clearing time and the like | 0.8, 3 %, 1 s | `campus_ratings.py` | assumed | in the schedule | no: E2-15 |
| Derating in the investment | none | `campus_invest.py` | default | **no** | no: E2-10 |
| Design margin, outage rule, power factor at the connection | 20 %, on, grid code | study request | typed or suggested | yes | yes |
| Limits at the connection and in the campus | by profile | `grid_codes.yaml` | grid code with clause, or assumed | yes, with source | yes, own profile |
| Voltage limits and loading in the outage screens | 0.9 to 1.1 pu, 100 % | `contingency.py` | assumed | in the assumptions list | by profile in the planning screen only |
| Prices, lifetimes, discount rate | library | `campus_assets.yaml` | citation or assumed, per value | tagged | own library; the project's own rate replaces the 7 % |

### Do typed values survive?

Checked on #3156, which carries the grid study into copies. `repro/e2_typed_values_survive.py` types a new value into every field of the catalogue that a network of ten asset types takes, and into 59 project settings, and reads each back.

| Step | 171 network fields | 59 settings |
|---|---|---|
| Save As, a scenario, the project file and back, restoring a snapshot | all kept | all kept |
| netCDF, CSV and Excel (older layout) and back | all kept | not in these files |
| A solve, and a solve with the AC power flow (networks that can be solved: 116 and 77 fields) | all kept, except two: E2-22 | not run |

The campus file, its settings and the uploads travel with Save As and a scenario since #3156. The project file leaves out the grid run's settings (margin, N-1, grid code), and a snapshot leaves out the whole grid study: both are filed with #3156 (`.scratch/copies-carry-grid-study/issues/` 01 and 02).

Not tried: 28 settings that hold lists, tables or fixed words, the Excel input workbook that makes a new project, and hourly values.

### One-phase and two-phase faults, and earth-fault relays

`repro/e2_faults_in_phases.py` solves each fault in the three phases a, b and c, in kV and ohm, without sequence networks. The network is a 110 kV grid, a 40 MVA transformer, a ring of three 20 kV cables, a generator set, a battery and a 20/0.4 kV transformer. It runs 60 cases: five kinds of transformer and earthing, three kinds of generator earthing, with and without an earthing transformer, with and without the battery.

4,200 currents were compared: one-phase, two-phase and three-phase, maximum and minimum, on the grid and as an island, and five earth-fault relays in each case. 4,180 agree within 0.01 %. In the other 20 both calculations give zero, apart from rounding.

The current of a relay on a transformer is right for one side only, and the side is not stated: E2-24. The factor for the minimum at low voltage is the one of E2-08, used here too.

Not covered: transformers off their rated ratio, series capacitors, and batteries that feed negative-sequence current.

## 9. Not checked

- IEC 60909-0 and IEC 62271-1: checked since against published texts, see `e2-iec-factors.md`. The text for m and n is still missing.
- Generator reactive limits and slack sharing: the flow has neither (see section 1 and GridSpine coherence 11).
- The remedial walk with redispatch, the angle limit, lambda: read, not recomputed.
- Harmonics, flicker, voltage stability, ride-through and frequency: not in this area's brief.
- Three-winding transformers and series capacitors in a load flow or fault: not recomputed.
