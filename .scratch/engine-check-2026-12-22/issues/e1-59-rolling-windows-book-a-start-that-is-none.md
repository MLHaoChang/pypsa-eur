<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-59 Each later rolling window books a start for a unit that keeps running

Status: closed, the same fault as E1-36 (found by its builder, 2026-12-24)
Rank: A proposed, GK A decides
Found by: the builder of E1-57 on master, 2026-12-24; not repeated by the coordinator

In rolling windows an on/off unit with a minimum up time of 0 (PyPSA's default) that runs on across a window's edge is booked one more start in the first hour of the next window, with its start cost. Small case: 6 hours in windows of 2, on throughout: 2 starts booked, 0 when solved in one piece. With a minimum up time of 1 or more it is right.

**Do**
1. A unit that ran in the last hour of a window starts the next one as running, whatever its minimum up time; a unit that was off pays its real start.
2. Check stage by stage solves, and what counts starts later (unit starts in the results, start cost in the figures and the business case).
3. A solve rule for stored plans solved in windows that this can reach, no others.

**Tests:** the small case gives 0 starts; a real start on a window's first hour is booked once; the shut-down cost the same way; the plan in windows against the plan in one piece where both must agree; generators and links; minimum up time of 1 unchanged.
