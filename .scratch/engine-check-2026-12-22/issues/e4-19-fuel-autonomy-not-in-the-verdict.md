<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-19 — A tank that lasts 2.4 hours of the 24 asked for does not stop "survives", and an empty or closed tank passes

Status: ready-for-agent
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/` unless they start elsewhere.

**What is wrong.** Three faults in the fuel check, for gensets drawn as links from a fuel bus.

1. A tank that is too small sets a "fail" inside the result, but the island verdict never reads it. The plan's own solve does not either when the tank has a fixed size: with 60 MWh it ends optimal and names no shortfall.
2. Fuel that must stay in the tank counts as usable.
3. A tank that is switched off or not built yet counts in full.

**Reproduction.** `repro/e4c/e4c_fuel_autonomy.py`: 10 MW critical load, gensets of 40 % efficiency, 24 h asked for. By hand 10 x 24 / 0.4 = 600 MWh.

| Tank | Island verdict | Fuel check | Real hours, by hand and by dispatch |
|---|---|---|---|
| 600 MWh | survives | pass | 24 |
| 60 MWh | **survives** | fail, 60 of 600 MWh | 2.4 |
| 600 MWh, half must stay in | survives | **pass** | 12 |
| 600 MWh, switched off | survives | **pass** | 0 |

**Who sees it.** The microgrid run's island rule reads "survives". Its fuel rule always says "the gensets draw no modelled fuel", which is not true for this site. The island report has a fuel column that reads the same check, so cases 3 and 4 do not read "fail" there. The shipped templates draw their gensets without a tank: there the 24 h is a typed requirement that nothing checks, and the run says so.

**Line at fault.** `island_survival.py` `survival` (looks at event rows only); `pypsa-gui/backend/services/solver/island.py:1771` `_fuel`: `n.stores.index[n.stores.bus == bus]` and `fixed += val`; `pypsa-gui/backend/services/run_gates.py:1265` `_mg_fuel`.

**Fix.** Count usable fuel, active tanks, per period. A fuel fail makes the plan fail, with the hours it lasts. The run's fuel rule reads the check when there is one.

**Test.** The table above.
