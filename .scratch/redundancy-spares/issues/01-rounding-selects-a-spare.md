<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Rounding in the solve selects a spare the site does not need

Status: done in the PR of this branch (E4-31)
Review: GK A2

`services/adequacy/redundancy.select_redundancy_option` takes the lowest cost to the last digit. Where no option builds anything, all costs are equal, and the rounding of the solve decides.

| Template | No redundancy, EUR/yr | Selected, EUR/yr |
|---|---|---|
| `eh_h2_hub` | 7,028,065.9338929495 | one parallel battery, 7,028,065.933892949 |
| `eh_h2_hub_staged` | 160,095,471.2213162 | spare generator, 160,095,471.22131607 |

Solved with a limit of 1 in 10,000 unserved and 3,000 EUR/MWh. The result was the same before and after E4-18 and E4-24.

## What to build

Costs that agree within the accuracy of the solve count as equal, and no redundancy wins a tie. Test: the two hubs select "base".
