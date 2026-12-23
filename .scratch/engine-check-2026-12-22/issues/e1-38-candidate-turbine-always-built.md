<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-38 A gas turbine candidate is always built

Status: ready-for-agent
Rank: A proposed (GK A confirms)
Found by: GK A, reviewing #3259; not reproduced by the coordinator

A new on/off unit whose size the optimiser chooses keeps PyPSA's default `up_time_before` = 1: it counts as already running before the first hour. With a minimum running time that forces it on, and so forces it to be built, even where it isn't worth it. The investment plan is then dearer than the least-cost one, without a word to the user.

**Do:** reproduce it on master first. A unit that isn't built yet can't have been running: set `up_time_before` = 0 (and the matching down time) for candidates, in every place that creates one. Check windows and staged plans, where a later window or stage starts from the state of the one before, and existing units, which keep their typed value.

**Done when:** a candidate that isn't worth building isn't built, one that is worth it still is, both against a hand calculation; the nine templates are shown before and after.
