<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 — The battery that reaches the fewest loads should give first

Status: needs-triage
Rank: B
Blocked by: E4-38 (`services/adequacy/aside.py`, `connected.stores_differ`)
Gated: GK A2 (14)
Likely files: pypsa-gui/backend/services/adequacy/mc.py; pypsa-gui/backend/services/adequacy/mc_zonal.py; pypsa-gui/backend/tests/test_charging_behind_shut_branch.py
Type: bug

## What

The outage simulation empties the fullest battery first. With two batteries that reach different loads, or the same loads in different hours, that isn't always the order that covers most. The simulation then shows too much shortfall, never too little.

Against the least shortfall the network allows (`_least` in `test_charging_behind_shut_branch.py`), 19 of 700 random networks with two batteries read too high. Three of them (`_random(seed, 2)`): 12 MWh shown against 1 (seed 692), 21 against 10 (seed 513), 77 against 75 (seed 269).

Until this is done, a missed goal of such a site says "with the fullest battery used first; another order can give fewer hours short".

## Acceptance

- The battery that reaches the fewest loads, or whose way shuts first, gives first. Opened and shut hours are inputs, so this is no foresight of outages.
- The random comparison: never below the least shortfall, and how many of the 700 stay above it.
- Batteries that reach the same loads in the same hours give as today, to the last digit; so do the nine shipped templates.
- The sentence on the missed goal goes where the order is exact.
