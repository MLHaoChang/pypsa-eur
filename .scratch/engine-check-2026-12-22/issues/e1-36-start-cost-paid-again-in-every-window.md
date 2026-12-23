<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-36 Solved in windows, a running unit pays its start cost again in every window

Status: ready-for-agent
Rank: B proposed (GK A confirms; A if a shipped template or the default path solves in windows with start costs)
Found by: GK A2 in the review of #3259; it was there before

An on/off unit that keeps running, with a minimum up time of 0, pays its start cost again in the first hour of every window.

**Case:** 8 MW for 6 hours, start cost 500: 548 solved as a whole, 1,548 in three windows. With a minimum up time of 1 it is 548 both ways.

**Do:** after #3259, use its start value for a window's first hour here too, for generators, links and process units. The stop cost and the first window (state before the study) need the same look.

**Done when:** the case costs 548 both ways for minimum up times of 0, 1 and 3; random cases never charge a start without a stop before it; the templates that solve in windows are compared before and after.
