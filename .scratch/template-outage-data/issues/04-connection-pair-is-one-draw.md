<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 A connection metered by two links has to be one draw in the Monte Carlo

Status: needs-triage
Type: engine

The hybrid plant imports through one link and exports through another. They are one connection and fail together. The Class-B link ranking takes both out in one contingency (`connection.connections`), by the text in `physical_connection` or, where no text is entered, by the layout.

The Monte Carlo does not run for this plant today: `archetypes.hub_boundary_copy` refuses it, because the export link still joins the site to the grid once the import link is removed. `test_the_monte_carlo_refuses_the_hybrid_plant` pins that refusal.

**When that refusal goes, the pair must be one draw.** Two independent draws would let the export run while the import is out, and would count about twice as many failures. Take the pair from `connection.connections`; the failure data may sit on either link.

`services/results/grid_risk_production.py` reads the failure data of the import link only. With the data on the export link alone it says that none are entered.
