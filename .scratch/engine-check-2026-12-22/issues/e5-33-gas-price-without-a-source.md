<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-33 The templates' gas price has no source

Status: ready-for-agent
Rank: B proposed (it sets the running cost of every gas unit in the data centre templates)
Found by: the critical reviewer of GAS-PRICE-ANCHOR-1

`eh_templates.py` gets its gas price, 67.65 EUR/MWh, from an engine running cost of 165 EUR/MWh and an efficiency of 0.41. The 165 has no source either.

**Do:** find a sourced price for industrial gas customers by country and size (Eurostat's half-yearly prices for non-household consumers come first), with taxes, grid fees and CO2 stated apart, year and heating value. Offer it as the default, marked with its source, changeable. Do the same for the diesel price. Name the efficiency of engines that already stand as assumed, apart from the one of a new engine.

**Done when:** no fuel price in a template lacks a source or the word "assumed"; the nine templates are shown before and after.
