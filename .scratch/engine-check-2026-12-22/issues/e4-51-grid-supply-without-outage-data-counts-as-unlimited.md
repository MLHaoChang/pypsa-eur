<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-51 A grid supply without outage data counts as unlimited, up to the size of the link

Status: ready-for-human
Rank: A (GK A2)
Found by: GK A2 (14) in #3305, 2026-12-23; the hub study on master has the same fault

`_grid_areas` keeps no area for a grid whose own units have no outage data, so the link's full size counts, whatever the grid can supply. Site: load 6 to 44 MW, one 5 MW engine at 1 %, a 60 MW link at 0.2 %, 120 h.

| Grid supply | Study's draws on master | By hand |
|---|---|---|
| 10 MW, no outage data | 0.29 h | 80.3 h |
| 10 MW, outage rate 1e-6 | 80.3 h | 80.3 h |
| 60 MW, shut in 3 of 6 hours by its availability series | 0.29 h | 60.1 h |

A connection contract smaller than the cable, or a supply shut at peak, is entered this way. A goal can read reached that the site misses by far.

**Do:** in `_grid_areas`, an area without outage data is one that never fails, with the size and the demand it has in each hour (a `GridArea` with no units and its own residual). The study, the front and the screening are then right together. It changes certified figures: an `ENGINE_REVISION` number from the merge lead, and a mark on stored studies whose grid side is smaller than its links. Say for each of the nine templates whether a figure changes. #3305 lands with it or after it.
