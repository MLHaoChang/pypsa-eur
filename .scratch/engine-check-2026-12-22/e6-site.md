<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6 — Site engines

Checked at origin/master, 2026-12-22. Report only; nothing in the product was changed.

## Inventory

| Figure | Unit | Formula | File:line | Recomputed how | Result |
|---|---|---|---|---|---|
| Reactive range row | Mvar | Σ P·tan(acos pf) ≥ 0.48·P | `pypsa-gui/backend/services/adequacy/grid_readiness.py:2250` | hand, clause text | WRONG E6-01 |
| Compliance: reactive, voltage, transformer | - | worst solved hour | `gridspine/static/campus_compliance.py:302` | demo run, extreme load | WRONG E6-07 |
| Harmonic voltage, per order and THD | % | h·S_h/S_sc, summation law | `gridspine/static/harmonics.py` | hand | formula right; sources WRONG E6-03 |
| Current distortion (TDD), no filter | % | √ΣI²/I_L | `gridspine/static/current_tdd.py` | hand | formula right; sources WRONG E6-03 |
| Resonance order | - | √(S/(c·Q)) | `gridspine/static/harmonic_scan.py` | hand: 9.53/8.94, 6.74/6.32 | right (9.6/9.0, 6.8/6.3; 0.1 step) |
| Filter TDD at minimum fault level | % | nodal divider | `gridspine/static/harmonic_filter.py:832` | hand nodal solve, 5 sites | right |
| Filter TDD at maximum fault level | % | not computed | `gridspine/static/harmonic_filter.py:832` | hand nodal solve | WRONG E6-02 |
| Filter verdict | - | TDD and resonance | `gridspine/static/harmonic_filter.py:598` | voltage screen, hand | WRONG E6-06 |
| Facility load, hourly | MW | IT·u·PUE(T) | `pypsa-gui/backend/project_templates/eh_templates.py` | hand, 8760 h | right (1.4e-14 MW) |
| Critical bus load | MW | 0.75 × facility | `pypsa-gui/backend/project_templates/eh_templates.py:1224` | hand | WRONG E6-04 |
| Period PUE, cooling plant on | - | (IT + losses + cooling)/IT | `pypsa-gui/backend/services/dc_cooling_plant.py` | hand | right (1.14085) |
| Water, cost, WUE | m³, EUR, L/kWh | factor × heat | `pypsa-gui/backend/services/dc_cooling_plant.py:617` | first law | WRONG E6-05 |
| Flicker Pst with GPU envelope | - | (Σt_f/T)^(1/3.2) | `pypsa-gui/backend/services/adequacy/grid_readiness.py:1184` | hand | formula right; battery credit WRONG E6-08 |
| Grid-code limits: EU, IEEE, NERC | - | table | `gridspine/templates/data/grid_codes.yaml` | compared from knowledge; only DCC Art. 15 fetched | no difference seen |

## Read only, no numbers recomputed

Nothing wrong seen, which is not a check.

- Unbalance, motor start, rapid voltage change
- Switchgear peak and thermal factors, cable voltage drop
- Ramp, oscillation and loss-of-load rows
- Architecture (redundancy) sizing formula

## Smaller points (D), not filed

- The converter-pack harmonic check always uses one fixed profile for its limits, not the project's grid code. The source text says so.
- With the cooling plant on, PUE counts cooling and UPS losses but no lighting or other auxiliaries.

## Not checked

- Equipment schedule: no quantity, rating or price recomputed (formulas read only; bays look doubtful: one per parallel cable run, none for the grid incomer, compensation or filter)
- Readiness overall count
- SSTI / unit interaction factor, sub-synchronous and torsional rows, voltage-stability rows
- Smoothing-battery size and the "after battery" values, beyond the flicker case
- Short-circuit ratio and energization peak, numerically
- Architecture and deployment costs, data-centre layout
- Grid-code texts other than DCC Article 15; the 500 kV voltage exceptions; the SAGC project profile
- Exchange with other areas and stale marking of these results
- The app in a browser: "who sees it" is read from code

## Owner choices

1. Reactive row (E6-01): judge the site's own Q against the band (recommended), or keep the capability test and rename the row.
2. Filter (E6-02, E6-06): design for current and voltage limits at both fault levels (recommended; filters get larger), or keep the design and state what was not judged.
3. Critical load (E6-04): derive it from the IT load (recommended; changes sizes in existing templates), or warn when the share is too low.

---

# Part 2: equipment schedule, readiness count and remaining rows

Same master (5e64adbec8), same day. Report only. The campus study was run through sizing, rating and purchase, without the harmonic stage; filter rows were checked by reading and by their price.

## Inventory

| Figure | Unit | Formula | File | Recomputed how | Result |
|---|---|---|---|---|---|
| Transformer rating | MVA | max S x 1.2, next standard size | `gridspine/static/campus_flow.py` | hand from the load-flow table, 6 templates | right |
| Transformer rows | - | one per group | `equipment_schedule.py` | against the single-line model | microgrid's missing, E6-11 |
| Switchgear rating | kA | Ik''·√(m+n) x 1.2 and ip x 1.2 | `gridspine/static/campus_ratings.py` | hand, every busbar of 9 templates | right |
| Switchgear bays | - | connections at the bus | `equipment_schedule.py:456` | hand count, 9 templates | WRONG E6-10, E6-09 |
| Cable section, runs, voltage drop | mm², % | current, 3 % drop, heat in a fault | `campus_ratings.py` | hand, all library cables, microgrid | right (0.0026 % at 90 °C resistance) |
| Converter and genset MVA | MVA | P/0.95 and P/0.8 | `gridspine/producers/campus.py` | hand | right; the fixed power factor is known (coherence 19) |
| Prices | EUR | library x quantity | `equipment_schedule.py` | hand | right; compensation unpriced, E6-10 |
| Total | EUR | sum of priced rows | `EquipmentScheduleTab.tsx` | sum | right for its rows |
| Hand-off to the investment case | EUR | quantity x unit price | `campus_electrical_service.py` | hand sum, 9 templates | each bought line once; gaps E6-11, double E6-13 |
| Readiness counts | - | rows per verdict | `grid_readiness.py` | own count, 6 templates | right; summary text WRONG E6-12 |
| Unbalance | % | 100·share·S/(Sk/1.1) | `gridspine/static/unbalance.py` | hand: 0.88 pass, 2.09 warn at limit 2 | right |
| Motor start | % | k·P/0.85·sin φ/(Sk/1.1) | `gridspine/static/motor_start.py` | hand: 14.81, 7.27, 0.81 | right |
| Rapid voltage change | % | (cos ψ·ΔP + sin ψ·ΔQ)/Sk | `grid_readiness.py` | hand: 3.178, 0.530; after battery 0.908 | right |
| Same, whole connection | % | P/Sk | `grid_readiness.py` | hand: 16.0 | right |
| Ramp | MW/min | dP/dt x 60 | `grid_readiness.py` | hand: 1404; after UPS 93.6 | right |
| Oscillation | % | 2A/P | `grid_readiness.py` | hand: 18.0, 13.09 | right |
| P-V nose | MW | E²cos φ/(2(Z + R cos φ + X sin φ)) | `gridspine/static/voltage_stability.py` | closed form, 14 periods | right within 0.2 % (54.01 against 54.08) |
| Q-V margin | Mvar | least Q over V | same | own scan, 14 periods | right (16.97 against 16.98) |
| Short-circuit ratio | - | Sk / inverter MW | `scr_gate.py` | hand: 5.682, 22.73 | right; MW read as MVA, said on the row |
| Energization peak | MW | load against import x efficiency + gensets N-1 | `site_peak.py` | hand: 47.24 against 69.8; step 1.01 | right |

## Totals

Schedule and investment case, EUR. They differ because the schedule describes the campus before the purchase (known, coherence 17).

| Template | Schedule | Investment case, first purchases |
|---|---|---|
| Data centre | 2,737,700 | 6,706,100 |
| Data centre, staged | 3,025,700 | 7,088,700 |
| Hydrogen hub | 6,961,600 | 6,961,600 |
| Hydrogen hub, staged | 3,779,600 | 7,387,600 |
| Ammonia, staged | 3,092,400 | 6,700,400 |
| Concentrator, staged | 1,240,600 | 1,584,200 |
| Microgrid | 553,173 | 621,600 |
| Microgrid, staged | 754,673 | 823,100 |
| Hybrid plant, flat price | 2,061,600 | 2,405,200 |

## Smaller points (D), not filed

- A data centre's UPS battery is listed as "Battery storage", not as UPS.
- All switchgear bays are bought in the first period, also those of units built in 2030 and 2035. The module says so.
- "Input checks before the run" also counts rows that need the campus run (voltage stability, planning criteria).
- The motor start row ignores resistance and active power; the rapid voltage change row does not. Both say so. A drive start reads 0.81 % by one and about 1.4 % by the other.

## Not checked in part 2

- Ring units and rectifiers: the campus file has no such equipment, so the schedule has no row to check.
- Folded rows of a deployment-unit layout; transformer groups with several units, cables at other voltages than 11 kV.
- Filter rows on a whole run; joint optimisation (MILP) purchases; renewals.
- Readiness counts of the ammonia, concentrator and hybrid templates.
- Batteries sized by a solve in the short-circuit ratio; cooling plant in the energization peak.
- The hybrid plant on its real market prices.
- The app in a browser.

## Owner choices, part 2

4. Bays for parallel cable runs (E6-10): one per feeder (recommended, the usual single-line), or one per run as now (higher cost, each run can be switched).
5. The bay on the grid side of the PoC (E6-10): count it in both tables (recommended, as the purchase does, with the existing switch for operator-owned switchgear), or leave it out of both.
6. A new cable that is not overloaded (E6-11): buy it like a new transformer (recommended), or list it as "not costed".
