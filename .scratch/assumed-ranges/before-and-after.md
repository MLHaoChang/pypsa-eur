<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The nine templates before and after the assumed failure data

Measured on 24 December 2026 with the reliability study. The gas supply line does not fail in either (E4-42).

**Before and after, all nine templates, over the app's own path.** Hours without electricity a year, averaged over the plan, with the 95 % range. 20,000 draws per figure, two independent random seeds (20261 and 77003), the second behind the slash.

| Template | Goal | Before | Good case | Bad case | Verdict today, on the average over the plan |
|---|---|---|---|---|---|
| Microgrid | 3 | 2.28 (2.15 to 2.42) | 1.95, exact | 13.9 (12.1 to 15.8) / 12.7 (11.0 to 14.3) | reached → **not decided** |
| Microgrid, staged | 3 | 1.98 | 1.95, exact | 7.5 (7.1 to 8.0) / 7.4 (6.9 to 7.9) | reached → **not decided** |
| Data centre | 3 | 19.3 (18.1 to 21.8) | 18.2 / 18.1, almost only the transformer's 18.13 | 105 (101 to 109) / 105 (101 to 109) | missed → missed |
| Data centre, staged | 3 | 18.8 | 16.5 (13.4 to 19.7) / 18.4 (14.8 to 22.0) | 108 (99 to 116) / 104 (96 to 112) | missed → missed |
| Hydrogen hub | none | 1.39 (0.83 to 1.96) | 2.0 (1.4 to 2.6) / 2.3 (1.7 to 3.0) | 13.4 (11.6 to 15.1) / 13.4 (11.7 to 15.2) | no goal |
| Hydrogen hub, staged | none | 2.4 | 2.6 (2.2 to 3.1) / 2.7 (2.3 to 3.2) | 15.8 (14.6 to 17.0) / 15.3 (14.1 to 16.4) | no goal |
| Ammonia, staged | none | 0.46 | 0.54 (0.43 to 0.64) / 0.55 (0.45 to 0.65) | 4.7 (4.4 to 5.1) / 4.5 (4.1 to 4.9) | no goal |
| Concentrator, staged | 3 | 1.40 (1.18 to 1.62) | 1.6 (1.2 to 2.0) / 1.9 (1.5 to 2.3) | 8.8 (7.8 to 9.9) / 9.4 (8.3 to 10.4) | on the average reached → not decided; **its first stage misses the goal**, see below |
| Hybrid plant | none | no electricity demand, so no figure | – | – | no goal |

**The staged templates, stage by stage**, hours a year in 2027 / 2030 / 2035. The owner has decided that the worst stage decides, never the average over the plan (STAGE-GOAL-1). #3164 brings that for the hours; until then the study still compares the average. Before: #3343's figures on master's data. After: 20,000 draws, seed 20261, second seed in brackets.

| Template | Goal | Before | Good case | Bad case | What it will read after #3164 |
|---|---|---|---|---|---|
| Microgrid, staged | 3 | 2.05 / 1.98 / 1.96 | 1.95 in each stage, exact | 9.2 / 7.4 / 7.1 (8.4 / 7.7 / 6.9) | reached → **not decided** |
| Data centre, staged | 3 | 18.4 / 19.1 / 18.7 | about 18 in each stage, almost only the transformer's 18.13 h | 102 / 101 / 113 (100 / 99 / 108) | missed → missed |
| Hydrogen hub, staged | none | 3.2 / 3.1 / 1.7 | 3.3 / 3.0 / 2.2 (2.7 / 4.0 / 2.1) | 24.5 / 17.7 / 12.2 (18.8 / 18.5 / 12.6) | no goal |
| Ammonia, staged | none | 0.3 / 0.6 / 0.5 | 0.5 / 0.6 / 0.5 (0.6 / 0.6 / 0.5) | 4.5 / 4.9 / 4.7 (4.6 / 4.4 / 4.5) | no goal |
| Concentrator, staged | 3 | 7.3 / 0 / 0 | 9.6 / 0 / 0 (11.5 / 0 / 0) | 53 / 0 / 0 (56 / 0 / 0) | **missed → missed**, by its first stage |

- **This replaces an earlier table that was wrong.** It ran each study with the app's general cost settings, not with the template's own grid fees and demand charges, so the study sized other plants than a user gets. The concentrator read 0 h and "reached" there, and the data centre 191 h in the bad case. The earlier tables of #3101 were made the same way. How it is measured now: `.scratch/assumed-ranges/measure.py` creates the project from the template and starts the study over the app's own routes.
- **"Before"** is master with #3101's data. The concentrator's figure is measured here, with the app's own number of draws; the others are from #3343, where the staged ones are given per stage and are averaged here over the 3, 5 and 10 years of the stages.
- **What decides "not decided":** on both microgrids the hospital feeder. On the one-year one the three diesels matter too. On the staged one the result says "That alone may not settle it": with the feeder at its good end and everything else at its bad end the site is at about 3.6 h/yr (bad case minus 5.83 plus 1.95). On the concentrator it is the grid connection.
- **The concentrator's shortfall is all in the first stage.** The study builds a battery of about 1 MW for 2027, for 3 MW of site services. That is about 10 to 12 h a year in 2027 to 2029 in the good case and 53 to 56 in the bad one, and none from 2030 on. So its first stage misses the goal of 3 in the good case too, and did before this PR. The figures cover the site services only; lost production is not worked out. The connection's longest repair (1,396 h) is longer than the 1,030 h simulated at a time, so they can come out too low; the result says so.
- **The bad case of the two microgrids contains the feeder's bad end**, 5.83 h/yr, which already misses the 3 h/yr by itself. The good case is almost only the feeder's good end, 1.95 h/yr.
- **Worked out by hand, not simulated:** the feeder's 1.95 and 5.83 h/yr. The simulation adds them to its own hours. They rest on 0.0208 failures a year of 93.5 h, and 0.0317 of 183.8 h.
- **The data centres** miss their goal in the good case too, so no assumed value decides there.
- The two seeds give the same verdict on every row, and no range reaches across a goal.

- **An example outside the templates:** the hospital of the site flow's tests (3 MW in 2027, 6 MW in 2030, three 2 MW diesels, goal 2 h/yr): 0.25 h/yr in the good case (0.04 to 0.45), 16.0 in the bad one (12.5 to 19.6), 20,000 draws.
