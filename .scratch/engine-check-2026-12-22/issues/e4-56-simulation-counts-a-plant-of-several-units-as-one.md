<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-56 The outage simulation counts a generator made of several units as one unit

Status: ready-for-agent (session_01G7qCukpB6eZD4YcgFCnWjQ), right after the reliability joins; plan to GK A2 first
Rank: A (GK A2, 2026-12-24)
Found by: GK A2 while ruling on E6-22 and E6-23, 2026-12-24

The adequacy simulation and its outage table draw one generator row as one unit, also when it stands for several. Where all units are needed, the result shows too few hours without supply. With 10 % out of service: one 40 MW unit gives 876 h a year, four 10 MW units about 3,013 h (1 - 0.9^4 = 34 %). With a spare unit it is the other way round: too many hours.

**Do:** draw as many units as the row stands for, each with its own failures and repairs, plus their shared causes where the model has them. The unit size comes from the one source of E6-23, stated with its origin and changeable (SOURCE-FLAG-1). Unknown size: say what was assumed. Same count in simulation, outage table, diagram, unit loss (UNIT-TRIP-1) and price. Older results out of date through the engine revision (number from the merge lead).

**Test:** the example above against the exact figures; with a spare unit; units that don't divide evenly; a single unit unchanged. Then: which of the nine templates have such a row, and their hours before and after, on the app's own path.

**Until then (E6-22's PR):** the integrated run says no "reached" where a generator with a known smaller unit size is simulated as one unit.
