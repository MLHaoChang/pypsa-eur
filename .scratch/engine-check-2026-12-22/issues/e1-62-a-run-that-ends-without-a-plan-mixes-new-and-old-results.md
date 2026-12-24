<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-62 A run in periods or windows that ends without a plan mixes new and old results

Status: ready-for-agent (session_01G7qCunu65TwcJf3FSH2pXE, after E1-56 and E1-57, before E1-36)
Rank: A (GK A, 2026-12-24; GO for the fix with eight points; lands after batch 29 and #3374)
Found by: GK A (74) on master, 2026-12-24; not repeated by the coordinator

**Case, period by period:** load 50 MW, one plant, 2030, 2035 and 2045, solved: 50, 50, 50 MW. Then the load is 20, 20, 30 MW and a new plant makes only 2045 infeasible. The run ends as "infeasible" and the network holds 20, 20, 50 MW. In windows the same: the first window is new, the second old. A solve in one go leaves the earlier results whole.

Right after the run, readers that check its status say "not optimal". Not checked: other pages, exports, sizes chosen in earlier stages, and a project that is saved and opened again.

**Do**
1. First check those readers and the saved project, and tell GK A: it decides the rank.
2. When such a run ends without a plan (infeasible, error, stop), put the earlier results and sizes back whole, as a solve in one go leaves them. If there were none, leave none.
3. The run's record says that the results shown are of the earlier run, or that there are none.

**Tests:** the case above for both kinds of run, each with an infeasible part, an error and a stop; sizes and prices too; the first run of a project; a run that ends with a plan unchanged; after saving and opening again.

**Found by the builder on master (2026-12-24):** a first run in periods or windows that fails in its last part shows a system cost marked "ready", and after saving and opening again the project reads "completed". With an earlier run, putting the inputs back makes the pages show the mix as current. #3393 is near, but about inputs.
