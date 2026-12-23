<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-42 The outage simulation leaves out the gas supply line

Status: ready-for-agent
Rank: A proposed (all gas engines of a site stop together; GK A2 confirms)
Found by: the failure data builder

Only the block diagram has the gas line. The reliability calculation treats gas engines as if their fuel never failed.

**Values (GK A2, `.scratch/assumed-ranges/gas-supply.md`):** normal 0.09 h/yr; bad end by country, Germany 0.78, unknown country 9.3.

**Do:** simulate the line as one outage of every unit that burns gas from it, with frequency and duration, country as an input. Ask whether the supplier may cut the gas under the contract; if so, gas-only units don't count as backup. Units with a second fuel and a store of their own keep running. Name what the figures leave out: extreme cold and a gas shortage.

**Until then:** a site that relies on gas engines never reads "reached".

**Done when:** a hand-calculated site agrees; the exact method and the simulation agree; the nine templates are shown before and after.
