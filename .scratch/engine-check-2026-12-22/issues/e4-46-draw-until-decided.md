<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-46 A reliability study stops at 2,000 draws, even where that doesn't decide the goal

Status: wontfix (same work as E4-32; build it there)
Rank: A proposed (GK A2 confirms)
Found by: the failure data builder, with the nine templates' table

A study draws at most 2,000 years. It checks only whether the average is precise enough, not whether the range clears the goal. The microgrid's bad case read 4.7 h/yr at 2,000 draws and reads 8.0 h/yr (7.3 to 8.6) at 100,000, which takes 2 seconds. The staged one needs about 50,000 (4 seconds) and then reads 2.8 h/yr (2.7 to 3.0).

**Do:** keep drawing until each case's range clears the goal, or a stated limit in draws or time is reached. The limit can be changed; the owner accepts runs of up to 24 hours. The stopping rule must allow for looking at the range several times. Without a goal, draw until the bad case's figure is stable to a stated precision. "Not decided" then says which it is: too few draws, with the number needed, or missing data, with the machines.

**Reuse:** #3230 does this for the reliability loops. One rule and one implementation for loops and studies.

**Done when:** the nine templates are shown with the draws each one took and the run time, also for sites with many batteries; a repeat with another random seed gives the same verdict.

## Method set by GK A2

The rule of #3230, plus at least 30 draws with a shortfall before "reached". Built under E4-32, after #3230 and E4-39.
