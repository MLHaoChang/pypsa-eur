<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-36 Solved in windows, a running unit pays its start cost again in every window

Status: ready-for-agent
Rank: A (GK A, 2026-12-24)
Found by: GK A2 in the review of #3259; it was there before

An on/off unit that keeps running, with a minimum up time of 0, pays its start cost again in the first hour of every window.

**Case:** 8 MW for 6 hours, start cost 500: 548 solved as a whole, 1,548 in three windows. With a minimum up time of 1 it is 548 both ways.

**Do:** after #3259, use its start value for a window's first hour here too, for generators, links and process units. The stop cost and the first window (state before the study) need the same look.

**Done when:** the case costs 548 both ways for minimum up times of 0, 1 and 3; random cases never charge a start without a stop before it; the templates that solve in windows are compared before and after.

## Added 24 December (GK A, review of #3333; checked in PyPSA's `optimization/constraints.py:285-295`)

The cause is wider than the start cost. PyPSA limits the hours a unit has been running to its minimum up time, so with a minimum of 0 (the default) every running unit reads as "off" at the start of each window. Likewise with a minimum down time of 0.

- The start is paid again (the case above).
- A stop in the first hour of a window is not booked: a single unit with a minimum down time of 3 hours comes back after 2.

This holds for every on/off unit solved in windows, not only for plants of several modules.

**Also do:** set the state at the start of a window from the last hour of the one before for every on/off unit, whatever its minimum times. **Also done when:** a unit with a minimum down time of 3 that stops in a window's first hour stays off for 3 hours, solved whole and in windows alike.

E1-59 was the same fault and is closed. Checked on the branch on 24 December: starts and stops in windows and stage by stage equal those of the solve in one piece. Waits for #3333, the finance chain and the shared deadline of #3369. It also covers E1-61 (the stored state 0.9999999999999992 is not read as "on"), closed too.

**Also done when (from E1-61):** a unit with a minimum up time of several hours, and one with a minimum down time, give the plan of the solve in one piece across a window edge, also when the solver returns the state as 0.9999999999999992; relaxed units unchanged.
