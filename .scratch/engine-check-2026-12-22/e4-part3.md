<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4 — Reliability engines, part 3

State: the functions the first two sessions left out, on master 5e64adbe. Method and ranks: `README.md` of this folder. Continues `e4-reliability.md`.

Paths are under `pypsa-gui/backend/services/adequacy/`. Evidence: `repro/e4c/`, run from that folder with `pypsa-gui/backend`, `pypsa-gui/backend/project_templates` and the repo root on `PYTHONPATH`; lines that start with `>` are the result.

## Findings

| # | Rank | Finding |
|---|---|---|
| [E4-15](issues/e4-15-grid-loss-cuts-one-connection.md) | A | Loss of the grid cuts one connection at a time: 0 MWh short, right 58,963 |
| [E4-16](issues/e4-16-lost-production-on-the-last-outage.md) | A | Lost production is read from the last outage's dispatch: 438 t, right 219 |
| [E4-17](issues/e4-17-sweep-skips-links-the-solve-sized.md) | A | Links sized by the solve are missing from the outage sweep: no row, right 4,380 MWh |
| [E4-18](issues/e4-18-spare-conversion-points-away.md) | A | The spare conversion path points away from the site |
| [E4-19](issues/e4-19-fuel-autonomy-not-in-the-verdict.md) | A | "Survives" with 2.4 h of fuel for the 24 asked |
| [E4-20](issues/e4-20-genset-proof-with-every-unit-in.md) | B | The genset proof keeps the spare genset in |
| [E4-21](issues/e4-21-outage-ledger-ignores-repair-time.md) | B | The outage-data record ignores repair time and basis |

## Inventory

"Right" and "wrong" mean recomputed by something other than the engine. "Read" is not a check.

| Figure | Unit | Where | Recomputed with | Result |
|---|---|---|---|---|
| Fuel needed for the autonomy | MWh | `solver/island.py` `_fuel` | by hand; dispatch from the tank | need right (600 MWh); fuel available and verdict **wrong, E4-19** |
| Island survival, battery energy | verdict | `island_survival.py` | by hand: 4 MW x 24 h / 0.95 = 101.05 MWh | right: 101.2 MWh survives, 100.9 fails |
| Island survival, templates | verdict | same | every start hour simulated, largest genset out, 24 h | microgrid and staged microgrid, 4 cases each: the 6 "survives" have 0 MWh short. The 2 "fails" (half the gensets, a quarter of the battery) not recomputed |
| Battery proof, energy at which it turns | MWh | `dc_backup.py` `_proof` | by hand from the hourly load | right: turns between 0.99 and 1.01 of 101.23 MWh (data centre at 0.6 load) |
| Genset proof, unserved | MWh | same | dispatch of the window | right with one connection, UPS apart (note 2); **wrong with two, E4-15**; one unit out not tested, E4-20 |
| Outage window | h, MWh | `outage_window` | the hourly peak | on the data centre it holds the peak hour; see note 3 |
| Redundancy, cost of the spare genset option | EUR/yr | `redundancy.py` | by hand | right: 24,254,357 |
| Redundancy, spare conversion | verdict | same | dispatch | **wrong, E4-18** |
| Outage sweep, expected unserved energy | MWh/yr | `sweep.py` | by hand; hourly sums | right: 4,380; hospital feeder 131.4; site transformer 315,605 with it out all year; grid import 58,963 against 59,559 at the site bus. **Links sized by the solve missing, E4-17** |
| Outage sweep, criticality | EUR/yr | same | rate x energy x value | right on the same rows |
| Lost product in one outage | t, EUR | `process_loss.py` `outage_loss` | by hand, ammonia template 2035 | right: 125; 0; 92.901 t at 800 EUR/t |
| Lost production per year | t, EUR | `expected_outage_loss` | by hand; dispatch | right on the solved plan; **wrong from the sweep, E4-16** |
| Outage-data record against the model | verdict | `asset_health.py` | by hand | **wrong, E4-21**; a rate that differs is found |
| Power swing against its limit | % of the connection | `grid_readiness.py` `_oscillation_row` | by hand | right: 6 %; fails at 5.9, passes at 6.1 |
| Ramp, MW/s to MW/min; ramp limit set, read, reset | MW/min | `grid_readiness.py`, `grid_limits.py` | by hand; read back | right: 0.25 to 15; limit 12.5 in the limits, the study basis and the flow, 4.0 after reset |

## Fuel autonomy: size, part load, delivery

- **Tank size:** checked, with the faults of E4-19.
- **Part load:** not modelled. One efficiency holds at every load. A fuel curve can be typed only for a genset without a tank, and there no autonomy is checked. Example, with typical diesel figures chosen here (0.0845 l/h per kW installed plus 0.246 l per kWh): at half load a kWh takes 0.415 l against 0.331 l at full load, so 24 h of fuel lasts 19.1 h.
- **Delivery time:** there is no such input. The hours asked for are typed, and nothing compares them with how long a delivery takes.

## How the results flow on

| Result | Goal check | Report | Finance |
|---|---|---|---|
| Island survival | same record, refused when the network or settings changed | not in the report as a verdict | no |
| Off-grid stress | same MWh, summed over connections (so E4-15 passes there) | same table | no |
| Lost production per outage | no | N-1 line recomputes it on the solved plan: right, and differs from the sweep (E4-16) | not followed |
| Redundancy options | no | the study's own table | the chosen option is not carried over |
| Backup proof and its cost against gensets | no | no | no; it stays on its card |
| Ramp limit | the study basis, same number | not followed | no |

The last column was read, by searching for the readers of each result; no finance figure was recomputed.

## Notes, rank D

1. **A tank as long as the average repair shows no loss.** The yearly loss takes every outage at the average repair time. With a 24 h tank and 24 h repairs the engine gives 0 t; with random repair times, as in the Monte Carlo, it is 80.6 t of the 219 t without a tank (closed form; simulated 80.0). Not said where the figure is shown.
2. **The outage proof leaves the UPS unused** (54.6 MWh short, 45.1 with its 10 MWh). On the safe side; not said.
3. **The outage window is the four hours of most energy.** That is the worst case for a battery. For gensets the worst case is the peak hour, which another load shape could put outside the window.
4. **The battery proof needs the strings charged within the modelled week.** On the data centre at full load without gensets it fails by 19.4 MWh although the strings hold 208 MWh for 175, because the connection has little to spare. The same table shows 545 MWh short outside the window, so the site fails either way.

5. **The "N-1" redundancy options take no unit out.** They add a spare and solve for the unserved-energy goal with everything running. On a site that meets its goal all options cost the same as the base plan, and the base plan is chosen (8,760,000 EUR in each row of the small case). The study table does not say this beside the name.

## Not checked

Process loss with several periods and with outages longer than the period; stress scenarios (class C of the sweep); the planning variant of the grid-loss test (read: same loop); the life-cycle cost lines of the backup comparison; the other rows of the grid limits screening (area E6 has them); `ram_exchange.py`; `solver/adequacy.py`.

## Owner's choice needed: E4-20, which gensets run in the backup proof

1. **The spare ones out, as for batteries (recommended).** Same test for both; some fleets that pass now will fail.
2. **All in, and the row says so.** No verdict changes; the comparison stays uneven.

## Owner's choice needed: note 1, how long an outage lasts

1. **Spread around the average, as in the Monte Carlo (recommended).** Tanks no longer show zero loss; figures rise where there is a tank.
2. **Always the average, and say so.** No figure changes; a tank looks better than it is.

## Owner's choice needed: fuel autonomy

1. **Usable fuel, the genset's fuel curve and a delivery time to compare with (recommended).** Two more inputs, each with its source.
2. **Usable fuel only, and say that part load and delivery are left out.** Less work; hours stay too high at part load.
