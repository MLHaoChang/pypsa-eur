<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-01 — The analytic reliability screening is wrong for units whose size is not a whole number of MW

Status: ready-for-agent; partly done (#3377), checked 2026-12-30; left: A single unit whose size is not a whole number of MW is still rounded to 1 MW steps in the capacity table; finer steps apply only to plants of several units.
Rank: A
Area: E4, COPT

**What is wrong.** The screening (COPT) builds its capacity table on a fixed 1 MW grid. A unit of 2.5 MW is treated as 2 MW half of the time and 3 MW the other half. The mean capacity is right, but the hours of shortfall are not.

**Reproduction.** `.scratch/engine-check-2026-12-22/repro/e4/e4_01_to_04.py`, part 1. Outage rate 5 %, constant load, 8,760 h.

| Fleet, load | Engine LOLE, EENS | Enumeration LOLE, EENS |
|---|---|---|
| 6 x 2.5 MW, 12.5 MW | 1404.5 h, 1772 MWh | 287.1 h, 769 MWh |
| 3 x 37.4 MW, 74.6 MW | 490.4 h, 2660 MWh | 63.5 h, 2404 MWh |
| 4 x 0.8 MW, 2.4 MW | 2145.9 h, 1285 MWh | 122.8 h, 102 MWh |
| 1 x 10.5 MW, 10.9 MW | 4599 h, 8519 MWh | 8760 h, 8103 MWh |
| 6 x 3.0 MW, 15 MW | 287.1 h, 922 MWh | 287.1 h, 922 MWh |

Second route: the engine itself with `delta_mw=0.1` gives the enumeration's LOLE on the first four, and the Monte Carlo agrees within its range (283 h, range 271 to 296, on the first). The error goes both ways: EENS is always too high, LOLE can be too low.

**Who sees it.** Results > Reliability (screening LOLE, EENS, peak hourly LOLP), the failure-mode table and its euro ranking, and the energy-hub study's class A rows. Any fleet with fractional sizes: small gensets, and every solved size. The four shipped data-centre, hydrogen and microgrid templates tried are not affected: all their units with outage data have whole-MW sizes. The answer check for COPT figures (`harness/copt_calculations.py`) already refuses such fleets, but the screen itself says nothing.

**Line at fault.** `services/adequacy/copt_endpoint.py:86` and `services/adequacy/eh_stages.py:1055` (`delta_mw=1.0`); the split is `copt.py` `_unit_states`.

**Fix.** Choose the step from the fleet: the largest step that divides every capacity to 1 kW, with a floor that keeps the table bounded; if the floor bites, state the step and the error it leaves. The load needs no grid: the table is already read exactly at any load.

**Test.** The table above through `build_copt_payload`, against enumeration to 1e-6; RTS-79 and RBTS anchors unchanged.
