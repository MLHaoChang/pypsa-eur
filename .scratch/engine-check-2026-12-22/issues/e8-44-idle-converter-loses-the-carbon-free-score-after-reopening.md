<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-44 A site whose converter stood idle loses its carbon-free score after saving and opening again

Status: ready-for-agent (the score itself is fixed in #3068; here only point 2, other readers, by a fresh builder)
Rank: B proposed (a figure disappears, none is wrong; GK A2 confirms)
Found by: GK A2 (14) while reviewing #3068, on master, 2026-12-24; not repeated by the coordinator

A site has a converter (electrolyser, fuel cell) whose links were all idle in the solve. Right after the solve the carbon-free share and its hourly rows are there; after saving and opening the project again both are gone.

Cause, confirmed by the second pass (18) with a real solve, save and open: columns that are 0 in every hour are not written to the file (PyPSA's export leaves out values equal to the default), so the reopened network has no flow column for the link and the score reads it as unknown instead of 0.

**Do**
1. Reproduce, then read a missing flow column of a solved network as 0 where the file format leaves it out, in one shared place; a network that was never solved stays unknown.
2. Look for other readers that make the same mistake (reports, dispatch views, loss and cost figures) and list them in the PR.

**Tests:** solve, save, open: score and hourly rows the same for idle, partly idle and working converters; an unsolved project still says that there is no result.
