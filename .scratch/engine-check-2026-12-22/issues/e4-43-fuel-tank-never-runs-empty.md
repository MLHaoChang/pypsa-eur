<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-43 A fuel tank never runs empty in the outage simulation

Status: ready-for-agent
Rank: A proposed (GK A2 confirms)
Found by: the builder of E4-39

A generator with a tank for 24 hours counts in the sampled years as able to run through an outage of any length. The hours short, and every upper end built on them, can be too low where a unit with its own tank carries a long outage. The second engine type (issue 38) rests on such a tank.

**Do:** carry the tank's level through the simulated outage like a battery's, with refilling at a stated delivery time, marked assumed. The tank size is already decided as an input (FUEL-TANK-1). Several units on one tank share it. Agree with GK A2 how the exact method and the upper ends treat it.

**Until then:** a named limit in the result: "assumes the fuel lasts through every outage".

**Done when:** a hand-calculated outage longer than the tank agrees; with a very large tank nothing changes; the nine templates are shown before and after.
