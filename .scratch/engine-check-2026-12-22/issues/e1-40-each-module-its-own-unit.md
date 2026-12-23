<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-40 A plant of several modules can come out too cheap when its ramp limit binds

Status: ready-for-agent (after #3259)
Rank: A
Found by: GK A (74), reviewing #3259

The modules of one plant are planned as a number of running modules and one total output. A module that starts or stops is held to its limit only through the change of the total. With the two rows asked for in #3259, 6 of 105 random plants are still too cheap, by up to 25 %. No template is affected at its shipped ramp rate.

**Do:** plan each module as a unit of its own where the ramp limit can bind within one time step, with an order between equal modules so that the solve stays fast; elsewhere keep today's form.

**Done when:** all 105 random plants match the same modules as separate units; templates unchanged; solve time shown before and after.

**Update 2026-12-23 (GK A):** in small random cases a plant of modules comes out up to 61 % too cheap, not 27 %. Lands directly after #3259 (which waits for E1-39 PR 1). Also solves E1-44.
