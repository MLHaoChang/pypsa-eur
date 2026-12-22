<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7-06 (C): on the microgrid neither planning loop can repair a reliability shortfall

Status: needs-triage
Area: E7 chain, the way back

The microgrid as shipped misses its outage goal. The energy-cap loop answers, correctly, that a cap cannot help and names the reserve-margin loop on the same tab. That loop refuses: `mainland_supply` has no outage data. But that supply sits behind the tie that is open in every hour, so it counts for nothing whatever its rate.

Shown by entering any rate (1 %) for it: the loop then runs, credits no mainland power, sets a margin of 198 %, builds 0.47 MW more diesel and 0.40 MW more battery, and yearly cost goes from 3 473 806 to 3 515 381 EUR. The sampled outage hours go to 0.

**Reproduce.** Project from `eh_microgrid`, solve, `harness/e7_loop.py <project> coupling_loop 3`, then `margin_loop 3`.

**Line.** The unpriceable-asset check of `services/solver/adequacy.py` `reserve_margin_facts`; it does not leave out members of an import group whose Link delivers nothing.

**Fix.** Do not ask for outage data of a supply whose import Link has no capacity in any hour; name it as not counted, as the Monte Carlo already does. Test: the shipped microgrid runs the margin loop.
