<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-06 · A · Start costs count once per modelled day, not once per day of the year

Status: needs-triage

**Wrong.** The investment case reads each asset's running cost from `n.statistics.opex` (`services/results/value_flows.py` `_asset_costs`). For start costs that function adds the modelled starts without their snapshot weight, while the solver's objective weights them.

One genset, 100 EUR per start, one day standing for 365 (`e5-scripts/curve.py`): two starts in the modelled day.

| | EUR/yr |
|---|---|
| running cost by hand, without starts | 4 695 360 |
| `n.statistics.opex`, read by the case | **4 695 560** (starts: 200) |
| solver's objective | 4 768 360 (starts: 73 000) |

**Routes.** 2 starts × 100 EUR × 365 days = 73 000; the objective minus the running cost by hand is 73 000 too.

**Who sees it.** Any project with start costs solved on representative days or weeks: running costs in the case are too low, by up to the weight (52 for one week a year). A full hourly year is right. E1 should check the cost breakdown, which reads the same PyPSA statistics.

**In a complete investment case.** `eh_microgrid` with its three diesel units made committable, minimum load 30 % and 500 EUR per start (`e5-scripts/start.py`; the template models one week, weight 52.14). Two units start once in the modelled week. Each one's running-cost line holds 500 EUR of start costs a year; the solver paid 26 071 EUR for each. The case is 51 143 EUR a year too cheap.

**Fix, for the builder.** Weight start and stop costs like the objective, and test that the case's running costs plus fixed terms add up to the objective.
