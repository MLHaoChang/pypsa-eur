<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01: Count a real transformer at the connection point as a grid connection

Status: needs-triage

The reliability simulation reads a site's grid connections from its import Links. A site drawn with a real transformer (a Transformer component) at the connection point has none. The battery rule (BATTERY-RELIEF-2) then says "The app can't tell which connection limits this site", holds the batteries and shows the figure with their help beside the result. A goal is met only when both figures meet it.

**Wanted:** the simulation samples the transformer's outages and size as it does an import Link's, so the site gets one figure.

**Test:** one connection drawn as two Links and as two transformers gives the same expected shortfall and the same treatment of each battery.

**Where:** `services/adequacy/link_supply.py`, `services/adequacy/grid_connection.py` (`unknown_causes`).
