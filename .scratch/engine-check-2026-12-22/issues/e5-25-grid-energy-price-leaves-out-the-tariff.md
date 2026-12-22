<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-25 · The study's "Grid energy price" leaves out the tariff's energy charge

Status: needs-info

Found by the finance and engine reviews of PR #3159.

**What happens.** The study variable `grid_energy_price` (`services/study/system_type_map.py`) multiplies the price on the grid asset. The energy charge of the project's import tariff is added at the solve and does not move. Finance found such a charge in 7 of the 10 templates it loaded, so a step of +20 % moves less than 20 % of what the site pays per MWh.

**Since #3159** the map says so: the axis reads "Market price, without the tariff's energy charge", and a sentence says that the charge stays as it is.

**Sales.** The market price also sets what the site earns for exports; the energy charge does not. Whatever the factor comes to mean, sales move with the market part only, and the map says so.

**To decide.** What the factor should mean:
1. The market price only, as now, with the words from #3159.
2. Market price and energy charge together: all that the site pays per MWh drawn.
3. Two factors, one for the market price and one for the tariff's energy charge.
