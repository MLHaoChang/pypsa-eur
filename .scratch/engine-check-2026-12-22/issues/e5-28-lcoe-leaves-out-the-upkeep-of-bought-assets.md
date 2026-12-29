<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-28: the LCOE leaves out the upkeep of what the project buys

Status: done (#3146 for the figure, #3248 for the tests and the missing reason)
Rank: A

## What happens

An investment case with a comparison site shows an LCOE without the upkeep and running cost of the assets the project buys. A higher upkeep even lowers it. The NPV and the IRR are right.

## Why

`services/finance/engine.py`, `_asset_costs`: a cost line that the comparison site also books counts as shared and is left out. The comparison site books a new asset's upkeep at a size near 0 (−0.00001 EUR a year), so the line is there without its cost.

## Example

4 MW of PV with an upkeep of 10,000 per MW and year, US tax, 10 % cost of equity: the LCOE falls by 1.29 per MWh. It should rise by 4.86 (40,000 a year rising 2 %, less 21 % tax, over the energy).

## Fix

#3146 (E5-02) corrected the figure: `added_energy.added_costs` nets the running cost of the owner's units with its sign. #3248 keeps the example above as a test on a solved case, with two for E5-29 (bought gas counted as electricity, tonnes and kilograms counted as MWh), and gives a case that makes no electricity and has no comparison site its reason: its LCOE was empty without one.
