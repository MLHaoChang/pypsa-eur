<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# E3-14 Campus cables have no years: studies and exports hold cables that aren't built yet

Status: ready-for-agent (session_01G7qCunhfVJssgNSWeBDojd), after E3-13
Rank: A proposed; GK GridSpine confirms. No template known to be hit; to be checked for a campus built from a staged template
Found by: its builder, by running the exports, 2026-12-24

The PSS/E and PowerFactory files for a 2030 hour hold a line built in 2040 in service. Units follow their stage, cables don't: the campus draft copies every line without its build year. The campus studies start from the same draft; not run yet.

**Decided (coordinator):** each campus cable and transformer gets its years and is out of service in the other stages, for the studies and all exports. An old campus file without years: say so, don't guess (OLD-PROJECTS-1: no repair code). First step: run the campus study on the example and on a campus drafted from each staged template.

**First step done (2026-12-24):** no template hit: campuses drafted from all five staged templates hold only the grid connection, the site transformer (data centre), the sea cable and hospital feeder (microgrid), all from 2027 with fixed sizes; the full study wasn't run. The example is hit in the campus power flow too: 2030 shows 45.4 % per cable with three cables, right is 68.2 % with two; voltage 0.9983 instead of 0.9975. Rank A for users' own staged grids.
