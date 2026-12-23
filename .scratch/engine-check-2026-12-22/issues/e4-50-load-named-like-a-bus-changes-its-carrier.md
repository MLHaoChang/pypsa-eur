<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-50: a load named like a bus decides whether that bus counts as electric

Status: ready-for-agent
Rank: B (proposed; GK A2 decides)
Found by: the builder of the hourly product goal and the second pass on #3294. Confirmed by reading master, not run.

`metrics.electrical_columns` looks for a load of the given name before it looks for a bus. That is right for the columns of the load capture. But `mc.py`, `copt.py`, `link_supply.py`, `critical_feeders.py`, `activity.py` and `dtc.py` ask it about bus names. An electric load that has the same name as a hydrogen bus then makes that bus electric; a hydrogen load named like an electric bus makes that bus not electric. The outage study counts the wrong buses, without a word.

## Fix

- One function that looks up buses only, with the same carrier rule; every caller that passes bus names uses it. The load lookup stays as it is for load columns.
- Go through every caller and say in the PR which kind of name it passes.

## Tests with values that must come out

- An electric load called like a hydrogen bus: the bus is not in the electric set; loss of load equals the one with the load renamed.
- A hydrogen load called like an electric bus: the bus stays electric.
- The nine templates: every figure unchanged. If one changes, stop and report it.

GK A2, 2026-12-23: `multi_energy.carrier_columns` has the same fault, only for captures without totals by load; it may stay. Built in #3301.
