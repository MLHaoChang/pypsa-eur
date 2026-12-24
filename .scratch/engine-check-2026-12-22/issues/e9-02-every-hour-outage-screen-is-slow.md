<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E9-02 The every-hour outage screen takes long on a project with a full year of hours

Status: ready-for-agent, after E6-18 and E6-19
Rank: B (no figure is wrong; RUNTIME-24H-1 is met)
Found by: the builder of E6-18 and second pass (18), 2026-12-24

Since every hour is judged (E9-01), the hybrid plant template (8,760 hours, 5 outages) takes 3,092 s for the outage screen with one process on a busy machine, plus 1,368 s for purchases. The data centre's week stretched to a year: 26 min with four processes. The other templates aren't hit hard.

**Do:** 1. Measure where the time goes per hour. 2. Only changes that give the same table, digit for digit; never fewer hours (ACCURACY-FIRST-1). 3. Show "hours done / total" (#3172).
