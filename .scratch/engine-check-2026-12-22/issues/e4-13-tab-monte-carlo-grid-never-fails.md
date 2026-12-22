<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-13 — The Monte Carlo run on the Reliability tab takes the grid's own units as never failing

Status: ready-for-agent
Rank: A
Area: E4, Monte Carlo

**What is wrong.** Behind a marked grid link, the run samples the site's units and the link, but not the units on the grid side. The energy hub study samples both sides, and so does the screening since E7-02. The tab's run therefore reads too few hours of shortfall.

**Reproduction.** `.scratch/engine-check-2026-12-22/repro/e7/grid_side.py`. Site: engines of 20, 15 and 10 MW, load 6 to 44 MW, a 12 MW link. Grid: units of 30 and 25 MW (outage rates 4 % and 10 %), 35 MW of load. 120 h.

| | Hours short | MWh not served |
|---|---|---|
| Full enumeration | 4.24 | 27.5 |
| COPT screening | 4.24 | 27.5 |
| **The tab's Monte Carlo**, 20,000 draws | **3.25** (3.10 to 3.39) | **16.9** (15.8 to 18.1) |

**Cause.** `mc_loop_runner.start_mc` builds its fleet with `link_supply.assemble_fleet`, which has no grid side. The study adds the second area in `eh_stages.scope_fleet`.

**Fix.** The run reads both sides through `eh_stages.scope_fleet`, so that the tab, the study and the screening count the same units. Check the loops that share `assemble_fleet`.
