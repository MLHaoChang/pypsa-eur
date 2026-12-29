<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 02 (C): the staged concentrator example misses its reliability goal in 2027

Status: needs-triage (waits for the owner's answer on the rule)
Blocked by: `claude/battery-cell-life` (#3116) and OUTAGE-DATA-4, both on master

`eh_concentrator_staged`, goal 3 h/yr, 2,000 runs: 2027 has 8.40 h/yr (7.08–9.72), 2030 and 2035 have 0.

**Cause.** The 3 MW of site services hang on one grid connection (out 0.2 % of the time, 12 h per repair). The plan builds
40 MW of solar for 2027 but its first battery, 11 MW / 44 MWh, only for 2030. A grid outage at night in 2027 therefore
cuts the services. Without grid outages the shortfall is 0 in every period.

**Repairs** (2,000 runs each on the study's own plan; costs from the example's own data, not discounted)

| Repair | 2027, h/yr | Extra cost |
|---|---|---|
| Build 5 MW / 20 MWh of the 2030 battery already in 2027 | 2.10 (1.63–2.58), reached | 0.48 M€ a year for three years, 1.43 M€ in all |
| The same with 4.5 MW / 18 MWh | 2.68 (2.11–3.26), not decided | 1.29 M€ in all |
| 3 MW diesel genset from 2027 | 0.53 (0.16–0.89), reached | 1.37 M€ to build, 0.15 M€ a year (2.7 M€ over 18 years) before fuel |

The genset's outage data (5 %, 50 h per repair) are an assumption. The battery's cost is its yearly cost per MW in the example.

**First.** #3116 changes this example's battery (19.0 to 5.2 MW in total) and OUTAGE-DATA-4 raises the grid connection's
outage to 18.4 h/yr. Solve and size the repair only once both are on master; the figures above are from before them.

**Fix.** Give `bess_new_2027` a minimum size of 5 MW in `project_templates/eh_concentrator.py`, solve again and check that
every period reaches the goal. The solve may then choose another plan for 2030; the figures above keep the rest of the plan.

**Not covered.** The simulation counts only the 3 MW of services as demand. The mills, crusher and flotation (about 20 MW)
stop in an outage, and that loss is not in the hours. Name it in the result beside the hours ("production lost, not
counted in the hours") if the study has it; else say in a line that it isn't counted.
