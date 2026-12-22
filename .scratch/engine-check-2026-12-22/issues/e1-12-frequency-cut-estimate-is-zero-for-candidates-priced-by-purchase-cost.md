<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-12: The cost estimate of a frequency cut is 0 EUR for a genset priced by its purchase cost

Status: needs-triage
Rank: A

The estimate reads only the yearly capital cost, which is 0 for units priced by overnight cost, so such a unit is always named cheapest and free.

**Reproduction.** Costs of `genset_new` from `eh_datacenter`; shortfall met with 5.33 MW (inertia) and 20 MW (droop). Read from the solved template and its results.

| | |
|---|---|
| Engine | 0 EUR |
| Right | 266 079 and 997 796 EUR/yr (581 394.90 EUR/MW, 7 %, 25 years) |

Second route: annuity by hand. Run on a small network with these costs, not through the page.

**Who sees it.** Users of the frequency-cuts table (`CampusIslandCutsSection.tsx:235`). The solve itself is not affected.

**Line at fault** (under `pypsa-gui/`). `backend/services/solver/island.py:1117`

**Fix and test.** Use the annualised cost the solve uses. Test: the case above. Not in the reliability-loop list (E8).
