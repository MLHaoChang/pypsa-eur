<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-20: a unit with a minimum up time is forced to run at the start of every plan

Status: ready-for-agent
Rank: A

Found by GK A2 (14) during the review of E1-09.

PyPSA's default `up_time_before = 1` says that a unit has been running for one hour before the plan starts.
With `min_up_time = 24` the unit must then run the first 23 hours, needed or not, in single-year plans too.

- Small case of the reviewer: 9,400 EUR instead of 4,800 EUR.
- The form does not offer `up_time_before`, so the user cannot correct it.
- Templates with such units: ammonia, perhaps the concentrator. The effect on them is not measured yet.

## Asks

1. State the start condition: where nobody typed `up_time_before` or `down_time_before`, the unit has met its
   minimum times before the plan starts. Its first hour is free and books no start and no stop. (GK A2's ruling;
   "off before the plan" would charge a start to every unit that runs from the first hour.) A typed start holds.
2. Measure the templates that have a minimum up or down time, before and after.
3. A test with the reviewer's small case.
4. In plans of several periods, the condition holds at the start of each period too.

Taken by the builder of E1-09, as an own commit in that PR.
