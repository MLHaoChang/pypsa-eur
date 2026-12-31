<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-14 — A grid link drawn from the site to the grid is read from the wrong side

Status: done (#3154); merged 2026-12-24, checked against master 2026-12-30
Rank: A
Area: E4, site boundary

**What is wrong.** A link marked as the grid connection is taken to run from the grid to the site. Drawn the other way (first end at the site, power allowed backwards), the grid side is screened as the site, with no message.

**Reproduction.** `.scratch/engine-check-2026-12-22/repro/e7/grid_side.py`, last two lines; the same site as E4-13.

| Link | Hours short |
|---|---|
| Drawn from the grid | 4.24 (as full enumeration) |
| Drawn from the site, power both ways | 5.13 |
| Drawn from the site, power only towards it | 16.32 |

**Cause.** `eh_stages.hub_fleet_scope` turns a link round only when one side carries `eh_critical` or the study's boundary names the far side. The energy hub study reads the same function; its own figure was not run here. No shipped template draws its link this way.

**Fix.** Decide the grid side from what stands on each side or from the direction power may flow, or refuse and say why. #3126 changes this function.
