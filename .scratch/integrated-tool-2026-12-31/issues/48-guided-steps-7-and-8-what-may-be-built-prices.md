# Guided steps 7 and 8: what may be built, prices

Status: ready-for-agent
Blocked by: 46, 40, 22

Package C2 of `../plan.md`, step 5 of its order. Builder track: **Guided steps 1 to 8**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check, Finance for price fields.

Build order (files, slices, tests): `../orders/48-guided-steps-7-and-8-what-may-be-built-prices.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Units on offer, connection, area for new equipment with its margin; prices and contracts. One setting for the projection of all prices, with exceptions per value (LIBRARY-YEARS-1). VISUAL-INPUT-1 (owner, 31 December): inputs with many values are shown as a picture that changes at once, never a single value; which ones, and the rules, stand in `.scratch/one-template-2026-12-30/review-2026-12-31/checklist.md`, last section. Here: the main price as a curve on the page, the others by button.

## Done when

The area text (fits, within the margin, above it) follows each change.

## Functions (58, `../../one-template-2026-12-30/functions.tsv`)

- A04: Add a gas or thermal generator
- A05: Add renewable generator (wind/solar)
- A06: Add storage (battery, pumped hydro, CAES, flywheel, hydrogen)
- A07: Add electrolyser
- A08: Add fuel cell
- A09: Add heat source (heat pump, resistive heater, CHP)
- A10: Add thermal store
- A11: Add process unit (product per tonne)
- A18: Edit a generator's properties
- A19: Edit storage (unit or store) properties
- A21: Edit link/converter properties
- A25: Set converter/island control mode of an asset
- A26: Set unit size for reliability studies
- A27: Define a process recipe (inputs per unit of product)
- A71: Import tariff or PPA contract terms from PDF or live lookup
- A72: Apply a shipped cost reference to one asset
- B28: Set must-run floor
- B29: Derate output with temperature
- B30: Build a time-of-use price for generator or link
- B32: Build heat pump efficiency from temperature (COP)
- C09: Choose data-centre power architecture and backup candidates
- C11: Choose data-centre cooling plant (derives PUE)
- C33: Edit backup and islanding rules
- C35: Choose and assess data-centre backup design
- C54: Set min/max capacity per investment year (vintage bounds)
- E02: Set connection agreement (firm, non-firm, flexible capacity)
- E03: Define a group connection shared by several members
- E04: Build the import tariff (energy, demand, fixed charges)
- E05: Preview the bill a draft tariff would give
- E06: Fill tariff values from an uploaded PDF
- E07: Import a US utility tariff from a URDB file
- E08: Choose export and wholesale import price series
- E09: Upload or create a price or other time series
- E11: Fetch day-ahead market prices from ENTSO-E
- E12: Load CAISO nodal prices from a downloaded file
- E13: Set demand charge items, starting peak and power factor
- E14: Add a power purchase agreement (PPA)
- E15: Add a contract for difference (CfD)
- E17: Add an asset lease or energy-as-a-service contract
- E18: Add a retail supply contract
- E19: Fill PPA values from an uploaded PDF
- E20: See off-site PPAs and open them
- E22: Choose how the site earns (business case revenue preset)
- E23: Apply a market pack (reserve and market products by zone)
- E24: Define reserve products and their capacity prices
- E25: Exempt storages from the reserve backup obligation
- E32: Set grid carbon-free share and reference purchases
- E40: Ask the case to solve for the PPA price
- E63: See asset cost inputs in one table
- E64: See the estimated price effect of extending the grid connection
- F08: Set connection capacity (MW) by investment period
- F11: Edit or reset the electrical equipment library with prices
- F18: Jointly optimise electrical assets with the dispatch (MILP)
- G16: Grid connection extension card
- H70: Set what a Library series means
- H74: Edit the project electrical equipment library
- N08: Technology cost falling over the years, per kind of equipment
- N21: A unit with an upfront cost and no lifetime: the assumed years and its last year are named, and the real lifetime is asked for

## From the review of all templates (31 December 2026)

- [ ] Prices in the invoice's unit: EUR per litre with litres per kWh, EUR/t, EUR/kg, and the charge per kW of the monthly peak. The peak charge is set for own site, depot, port and campus; today no template has one.
- [ ] Battery: may it charge from the grid, cycles a year (task 91 makes them count).
- [ ] Surcharge for an island and household tariffs come from task 77.

Size: no change of size.
