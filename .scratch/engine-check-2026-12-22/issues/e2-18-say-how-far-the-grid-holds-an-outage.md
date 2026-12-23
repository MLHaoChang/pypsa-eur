<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-18 An outage without a solution does not say how far the grid holds

Status: fix in #3252 (open)
Rank: C
Size: S

**What.** With #3140 the connection check and the connection capacity name an outage that has no load flow solution before the site connects. They do not say why, so a user cannot tell a grid that collapses from a calculation that failed.

In the one-week study of the 39-bus case it is the grid in all 59 cases (six outages, 26 of 42 hours). With load and generation raised from zero, the load flow solves up to 81 to 99.6 % of the hour's load. The lowest voltage there is 0.70 to 0.84 pu, at the bus named in the study. The table is in #3140.

**Direction.** For each outage without a solution: raise load and generation of the hour together by halving steps, and say the largest share that solves with its lowest voltage and bus. "The grid itself does not hold the outage of BUS_17-BUS_27-1: it solves up to 93 % of this hour's load, with 0.76 pu at BUS_27." Where even a small share does not solve, say that the calculation found no solution. About 20 load flows per outage, so only when the capacity or the connection is asked for, not in the outage screen of every hour.

**Test.** The two 80 km lines of `test_loading_both_ends.py`: the share against the analytic limit of a line with a constant-power load.
