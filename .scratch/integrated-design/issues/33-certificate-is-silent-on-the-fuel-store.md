<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 33 The reliability certificate says nothing about the generators' shared fuel store

Status: ready-for-agent
Size: S
Review: GK A2, UX for the words
Blocked by: -. Same files as #3111; the second one merges

**The fault (master, read 22 December 2026).** The reliability diagram counts one fuel store for all diesels (`services/adequacy/bop.py`, `fuel_pool`, 0.05 failures a year, 24 h, judgement). The certificate's simulation counts none (`eh_study.py`, `eh_stages.py`: no mention of fuel) and does not say so. It does name the common causes that the user stored. Two views of one project therefore differ without a reason on the page.

**How much, simulated** (`../repro/example_fuel_store.py`, P0's simulation, no load flow; not run on master's certificate itself). Microgrid, goal 3 h/yr:

| Units added to the shipped sizes | Without | With the store | Verdict |
|---|---|---|---|
| none | 7.4 | 7.9 | missed either way |
| 1 battery of 3 MW | 3.2 | 3.5 | missed either way |
| 4 batteries of 3 MW, near the template's own solve (13.5 MW) | 2.2 | 2.3 | reached either way |
| 1 diesel | 2.3 | 2.7 | reached either way |

No verdict of these moves. It can on a site with diesels only: there the store adds up to 1.2 h/yr. On sites with a grid it counts only while the grid is out: at most 1.2 x 18.4 / 8,760 = 0.003 h/yr.

1. Now: the certificate names the store, with the library's value and "assumed", in the same row type as the stored common causes (`run_assumptions.common_cause_row`). No figure changes.
2. Later: issue 05, condition 10, draws it; the microgrid slice (17) does so first.

**Tests:** a site with diesels shows the row; a site on a gas line names the line, not a store; a site without generators shows neither.
