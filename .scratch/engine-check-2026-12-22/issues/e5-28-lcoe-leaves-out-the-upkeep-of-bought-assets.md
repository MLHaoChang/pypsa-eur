<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-28: the LCOE leaves out the upkeep of what the project buys

Status: ready-for-agent
Rank: A

## What happens

An investment case with a comparison site shows an LCOE without the upkeep and running cost of the assets the project buys. A higher upkeep even lowers it. The NPV and the IRR are right.

## Why

`services/finance/engine.py`, `_asset_costs`: a cost line that the comparison site also books counts as shared and is left out. The comparison site books a new asset's upkeep at a size near 0 (−0.00001 EUR a year), so the line is there without its cost.

## Example

4 MW of PV with an upkeep of 10,000 per MW and year, US tax, 10 % cost of equity: the LCOE falls by 1.29 per MWh. It should rise by 4.86 (40,000 a year rising 2 %, less 21 % tax, over the energy).

## Fix

A cost line of one of the project's own assets counts for what the investment adds: the case's amount less the comparison site's. The running cost of an existing set that takes over hours from another one is no cost of the investment. Shared lines of no project asset stay netted, value lines stay out. Stored cases it reaches read out of date.
