<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-32 A unit with a ramp limit can only start or stop at a high load

Status: ready-for-agent
Rank: A
Found by: GK A, master 4b07bcfc, 23 December
Related: E1-09 (the same rows), E1-30

PyPSA 1.1.2 builds the down-ramp row as p(t) - p(t-1) >= -RD*P*s(t) - RSD*P*(s(t-1) - s(t)). At a start this gives p >= (RSD - RD)*P. With RSD not set (= 1) and RD = 0.2, a unit must start at 80 % or more. The up row does the same to a stop.

**Small case:** 10 MW unit, minimum 40 %, ramp 20 %/h, cost 1, bought power 100, load 5 MW for 6 hours. The engine never runs the unit: 3,000. Without the ramp limit: 30. At a load of 8 MW it runs.

**Who has it:** the start and stop check, "binary" in Solver settings, any on/off generator with a ramp limit. `services/solver/committable_ramp.py` writes the same formula for the gas turbine candidates; not measured. The linearised ammonia figures don't change.

**Right rows:**
- up: p(t) - p(t-1) <= RU*P*s(t-1) + RSU*P*(1 - s(t-1))
- down: p(t-1) - p(t) <= RD*P*s(t) + RSD*P*(1 - s(t))

**Done when:** the small case gives 30, a hand case for a stop too; the gas turbine candidates measured; the nine templates before and after.
