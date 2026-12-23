<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-12 The voltage figures of a bus count hours whose power flow found no solution

Status: fix in #3152 (open)
Rank: A
Size: S, together with E2-02

**What.** The results card of a bus gives the lowest, highest and mean voltage of the AC power flow. It reads every hour, also those without a solution. There the flow leaves its last trial values, or none; the mean then counts the hour as 0 pu.

The four hours of E2-02, the fourth at P:

| P | Converged | Lowest | Mean | Right |
|---|---|---|---|---|
| 110 MW | 4 of 4 | 0.667 pu | 0.816 pu | same |
| 120 MW | 3 of 4 | -1.0e16 pu | -2.6e15 pu | 0.865 pu for both, over 3 hours |
| 150 MW | 3 of 4 | 0.865 pu | **0.649 pu** | 0.865 pu for both, over 3 hours |

The last row looks like a real, alarming voltage and is not one.

**Who sees it.** The results card of every bus after an AC power flow, and `/results/voltages`, which passes the trial values on. The canvas and the hour picker mark such an hour; the figures over the whole run do not.

**Line.** `pypsa-gui/backend/services/asset_results/compute.py:334` (`series_for`, no convergence mask) and `_wmean` (missing hours count as 0 with their weight).

**Fix.** Mask hours that did not converge in one place, where the AC tables are read, for losses (E2-02), voltages and flows. Leave missing hours out of a mean's weight. Say how many hours were left out.

**Test.** The table above.
