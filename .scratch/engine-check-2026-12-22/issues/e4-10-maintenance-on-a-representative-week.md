<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-10 — On a representative week, a maintenance window is either lost or counted 52 times

Status: ready-for-agent
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/`.

**What is wrong.** A window is stored as hours of the year. The Monte Carlo places it on the hours it has. With one week standing for the year (weight 52.14), a window outside that week does nothing, one inside it lasts the whole year. Both read "1 of 1 maintenance windows modelled".

**Reproduction.** `repro/e4/e4_10_maintenance.py`: 2 x 10 MW, 5 % outage, 10 MW load.

| Window on one unit | Week x 52.14 | Full year, same engine | Closed form |
|---|---|---|---|
| Hours 4000 to 4336 | **15.0 h** (10.5 to 19.4) | 36.7 h | 37.9 h |
| Hours 0 to 168 | **418.7 h** (384 to 454) | 28.8 h | 29.9 h |

**Who sees it.** The Monte Carlo panel's LOLE, EUE, verdict and firm credit. The shipped hub templates use representative weeks. The certification does not use windows and says so; the diagram's calendar view uses a full year and is right in its arithmetic (read).

**Also.** A staged project with a saved window gets a refusal ("not contiguous hours") for the whole run, although each stage is contiguous. That is a C.

**Line at fault.** `ram_inputs.py:739` `hour_of_year`, `:815`.

**Fix.** On an axis whose weights are not 1, spread the window: weight the hours with the unit out by window hours / year hours, as a separate run on the same draws, and mix the two. Until then refuse, naming the week. Check contiguity per stage.

**Test.** The table above, both axes.
