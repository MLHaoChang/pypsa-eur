<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-39 The outage simulation shows a range of 0 to 0 when two units rarely fail together

Status: ready-for-agent
Rank: A (false pass)
Found by: the P11 session on #3230's code; checked by GK A2
Builder: the one of E4-35, after it, with the shared bound the P11 session builds

**Hand case:** two units, either one carries the load, each out 1 % of the time, repair 200 h. True figure 0.876 h/yr. With 200 drawn years the range was exactly 0 to 0 in 15 of 100 runs, with no note, because the check for rarely drawn outages looks at one unit at a time. By hand they are out together about 1.75 times in 200 years, so 17 % of runs see nothing. A goal of 0.5 h would read as met.

#3230 is still better than master, so its approval stands.

**Done when:** the hand case never reads as met at a goal of 0.5 h, over many seeds; the bound covers any combination of units that causes a shortfall, not only pairs; nine templates before and after.
