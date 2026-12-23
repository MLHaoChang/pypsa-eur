<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-06 Fault levels leave out motors and do not say so

Status: fix in #3238 (open), MOTOR-RANGE-1 and 2
Rank: A
Size: M

**What.** Every load is ignored in the short-circuit calculation, also a load whose motor the project states (`motor_kw`, `start_method`). IEC 60909-0 counts motors in the maximum and peak current unless together they add at most 5 %. No result, assumption list or report names the omission, and the switchgear verdict is given on the lower figure.

Concentrator template, site bus 33 kV, mills of 6 MW each, started direct on line:

| Site bus | Engine | With two mills (2027) | With three (2035) |
|---|---|---|---|
| Ik'' max | 1.96 kA | 3.59 kA | 4.41 kA |
| Peak | 4.93 kA | 8.95 kA | 10.97 kA |

Two routes: pandapower's motor model on the engine's own network, and by hand: 6 MW / 0.85 = 7.06 MVA, times 6 (start current), times c = 1.1 gives 46.6 MVA or 0.815 kA per mill. Motor data other than kW and start method are the app's own start-screen values (0.85, 6). A step-down transformer between bus and mill, which the project does not state, would lower the share; it would not bring it under 5 %.

**Who sees it.** Short circuit, switchgear verdict, switchgear sizing and prices, equipment schedule, the short-circuit rows of the compliance table. Strongest where the grid is weak and the motors are large: mines, ammonia compressors, cooling plants.

**Line.** `gridspine/static/island_sc.py:machine_net` (loads are not looked at); `gridspine/producers/campus.py` does not carry the motor fields.

**Fix.** Carry motor kW, start method and start current to the campus unit; add direct-on-line and soft-started motors to the max and peak cases, not to the minimum. A drive (`vfd`) adds nothing unless it can feed back. A process load without motor data: name it beside the verdict.

**Owner choice**, when no motor data is given:
1. (Recommended) Show the level and mark the verdict "without motors: not stated", with the load it concerns. No invented data, and the user sees what to enter.
2. Assume a direct-on-line share per load type from the library, marked as assumed. Always a number, but the share is a guess.
3. Refuse the verdict until the motors are stated. Safest, but it blocks every campus with a process load.

**Test.** One bus, one feeder, one motor against the hand value above.
