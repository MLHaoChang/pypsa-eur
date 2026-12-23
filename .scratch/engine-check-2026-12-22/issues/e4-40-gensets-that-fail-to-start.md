<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-40 The outage engine doesn't know that a genset can fail to start

Status: ready-for-agent
Rank: A (false pass)
Found by: P0's microgrid simulation; checked by GK A2

The engine draws outages by the clock. A genset that fails when it is called, alone or several together for the same reason, isn't counted. On the microgrid 0.29 h/yr becomes up to 1.46, and the design with only the main board split would read "reached" wrongly.

**Rule (GK A2):**
- The total outage rate stays unchanged: failed starts are already part of it (5 % on the microgrid), so they must not be counted twice.
- Chance per start: normal case 0.13 % (well-maintained sets), bad end 1.88 %. Sources in P0's note, `claude/board-two-sections` @2b42edf7.
- Several gensets failing for the same reason: share published by the US nuclear regulator.
- All of these are assumed rows with a low and a high end, marked as assumed and editable.

**Order:** plan to GK A2 first. Touches `mc.py`, so on top of E4-35 (`claude/storage-carry-wip`). Generic for every unit that has to start.

**Done when:** hand cases for one set, for two sets, and for a shared cause; the engine matches P0's simulation with starts on the microgrid; nine templates before and after.
