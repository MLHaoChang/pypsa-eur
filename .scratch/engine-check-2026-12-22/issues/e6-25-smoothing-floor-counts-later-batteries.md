<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-25 On a staged plan the smoothing floor is met by batteries that come later

Status: ready-for-agent (session_01G7qCujS1pzRwQcdFrePppF), after E6-22/E6-23, before the E6-18 button PR
Rank: A (GK A2, 2026-12-24: a plan is shown as right that isn't)
Found by: GK A2 while reviewing #3366, also on master, 2026-12-24

With several investment periods the floor for load smoothing adds up all marked batteries, whenever they come. Reported example: two candidates, for 2027 and 2035, and a floor of 40 MW. The plan buys 0 MW for 2027 and 40 MW for 2035, in both battery layouts. 2027 runs without the smoothing it needs and nothing says so.

Not affected: the staged data centre template, whose only smoothing battery comes in the first period.

**Where:** `services/solver/envelope_floors.py` (`_power_floor`, `_energy_floor`, `smoothing_reach`).

**Do:** the floor for power and energy, and the largest size the batteries can reach, hold in each period with the batteries in service then. Use the one rule for "in service in this period" from E1-47/E1-49, not a second one. A period that cannot reach the floor is named on the page. Plans solved before read out of date (engine revision number from the merge lead).

**Tests:** the example by hand in both layouts; a battery that retires between periods; a plan without periods unchanged; the staged data centre before and after.
