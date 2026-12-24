<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-60 The island's ride-through leaves out losses and ratings on the way to its critical loads

Status: ready-for-agent (session_01G7qCujjHeZbTFZ2ns8JWbG, after E1-58; a short plan to GK A first)
Rank: A (GK A)
Found by: GK A (74) in the code, 2026-12-24; the effect on a solved template is not measured

`services/solver/island.py` compares the sum of the critical loads with the sum of gensets and storage. Links, transformers and lines between them count as free of loss and without a limit. In the shipped data centre that is the site transformer (99 %), in the microgrid the hospital feeder (98 %). So the reserve is 1 to 2 % short for the loads behind them, and a critical load that no source can reach counts as served.

The same rows size the site in the plan, so the plan, the check and the sizes in the island templates can change.

**Do**
1. Each critical load is served over the parts that lead to it, with their efficiency and rating, in the plan's rows and in the check alike.
2. A critical load that no source can reach in the island is named, and the island doesn't pass.
3. Parts out of service or not yet built in a period don't count (the in-service rule of E1-47/E1-49).
4. Stored plans and island studies this can reach read out of date, no others. Engine revision number from the merge lead.
5. All templates before and after: sizes, costs, verdicts. The owner sees that table.

**Tests:** a load behind a 98 % link needs 1/0.98 of its power from the sources; a link rated below its load fails; a load no source can reach fails; two loads over one shared link; a site with sources and loads on one bus unchanged.
