<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-23 The reliability check counts a new generator as one unit, the plan as several

Status: ready-for-agent (session_01G7qCujS1pzRwQcdFrePppF), with E6-22
Rank: B proposed (the cover asked for can make a plan too expensive); GK A2 confirms
Found by: the same session, same run, 2026-12-24

The new generator (36.67 MW) is one unit to the reliability check and 10 MW units to the plan (`firm_power_unit_mw`). The cover asked for is therefore 74.6 MW (grid + one 34.8 MW unit) instead of 59.8 MW: with 10 MW units there are more of them, so three can be out at once (grid 39.8 MW + two 10 MW units; corrected by the finder the same day, first given as 49.8 MW).

**Do:** one source for the unit size, read by plan, reliability check, failure table and price. State it with its source and keep it changeable (SOURCE-FLAG-1). No unit size known: say what was assumed. Related: UNIT-TRIP-1, #3344's unit counts (session_01G7qCumu8HVeYLgwxhyGRNU). Test: the numbers above by hand; one unit; units that don't divide evenly.
