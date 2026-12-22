<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-11: Horizon market value and capacity factor per carrier are averaged by years, not energy

Status: needs-triage
Rank: D

The horizon figure is not the row's own revenue divided by its own energy.

**Reproduction.** `eh_h2_hub_staged`, carrier table, horizon. Read from the solved template and its results.

| | |
|---|---|
| Engine | Wind 48.63, solar 19.61, grid 60.81 EUR/MWh; wind capacity factor 27.643 % |
| Right | 49.05, 19.87, 60.66 EUR/MWh; 27.674 % |

Second route: revenue and energy of the same table row.

**Who sees it.** Everyone on a staged project; under 1.5 % here, more when output changes strongly between periods.

**Line at fault** (under `pypsa-gui/`). `backend/services/results/carrier_kpis.py:95-160`

**Fix and test.** Divide the sums. Test: revenue / energy equals the shown value.
