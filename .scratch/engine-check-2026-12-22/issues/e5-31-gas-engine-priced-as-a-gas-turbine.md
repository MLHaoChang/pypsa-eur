<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-31 The library's gas engine carries the price of a gas turbine

Status: ready-for-agent
Rank: B proposed (finance confirms; it touches the data centre templates' totals)
Found by: the critical reviewer of ENGINE-PRICE-1, in technology-data v0.14.0

The row "Gas genset (OCGT)" costs 581 EUR/kW. That is the catalogue's open-cycle gas turbine (sheet 52, one unit of 100 MW). The gas engine in the same catalogue (sheet 51, 20 engines of 10 MW) is 0.4743 M EUR/MW x 1.3358 = 633.6 EUR/kW, about 9 % more.

**Do:** with finance: give the gas engine its own row (price, efficiency, upkeep, life and failure data of an engine), keep the turbine as a turbine, and let each template use the one it means. Check the other rows whose name and source sheet differ. Settle E5-30 (price year) first or together. Say what the sheet's price includes (connection, switchgear), so that nothing is counted twice.

**Done when:** every engine and turbine row names its sheet, unit size and price year; the nine templates are shown before and after; saved projects keep what they stored.
