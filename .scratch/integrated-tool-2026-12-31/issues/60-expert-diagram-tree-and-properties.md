# Expert: diagram, tree and properties

Status: ready-for-agent
Blocked by: 14, 20

Package C5 of `../plan.md`, step 4 of its order. Builder track: **Expert**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/60-expert-diagram-tree-and-properties.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Fixed areas, one control row, tree in five groups, add, connect, delete, tables; no card while the properties are open.

## Done when

A network can be built, changed and calculated without Guided.

## Takes in

EXPERT-WORKBENCH-1

## Functions (57, `../../one-template-2026-12-30/functions.tsv`)

- A01: Add a bus (node)
- A02: Add a line between two buses
- A03: Add a transformer between two voltage levels
- A04: Add a gas or thermal generator
- A05: Add renewable generator (wind/solar)
- A06: Add storage (battery, pumped hydro, CAES, flywheel, hydrogen)
- A07: Add electrolyser
- A08: Add fuel cell
- A09: Add heat source (heat pump, resistive heater, CHP)
- A10: Add thermal store
- A11: Add process unit (product per tonne)
- A13: Add any other model attribute at creation
- A15: Add shunt impedance
- A18: Edit a generator's properties
- A19: Edit storage (unit or store) properties
- A21: Edit link/converter properties
- A22: Edit line properties
- A23: Edit transformer properties
- A24: Edit a bus: name, voltage, position, energy-hub tags
- A25: Set converter/island control mode of an asset
- A26: Set unit size for reliability studies
- A27: Define a process recipe (inputs per unit of product)
- A34: Delete an asset, or a bus with everything on it
- A37: Browse assets in tables
- A38: Edit many values at once in the tables
- A53: Draw a site boundary and group buses into a site
- A54: Confirm the site location (coordinates)
- A69: Fill asset values from a CSV/Excel equipment list
- A70: Fill asset values from a PDF datasheet
- A72: Apply a shipped cost reference to one asset
- A76: Set X/R ratio of the grid connection point
- B28: Set must-run floor
- B29: Derate output with temperature
- B32: Build heat pump efficiency from temperature (COP)
- B41: Choose the project weather source and year
- C09: Choose data-centre power architecture and backup candidates
- C11: Choose data-centre cooling plant (derives PUE)
- C33: Edit backup and islanding rules
- C35: Choose and assess data-centre backup design
- C54: Set min/max capacity per investment year (vintage bounds)
- C56: Set existing capacity, retirement by age (no replace/upgrade function)
- E01: Set the site grid connection point (import and export link)
- E25: Exempt storages from the reserve backup obligation
- E63: See asset cost inputs in one table
- F03: Edit the campus electrical plant (form or YAML)
- F04: Set site type and point-of-connection data
- F05: Choose the grid code for the project
- F08: Set connection capacity (MW) by investment period
- F11: Edit or reset the electrical equipment library with prices
- F18: Jointly optimise electrical assets with the dispatch (MILP)
- G16: Grid connection extension card
- H59: Read a network diagram picture into a model
- H74: Edit the project electrical equipment library
- H78: Paste or drag new assets onto the canvas (editor palette)
- N06: Existing unit: year built, condition, end of life; replace, convert, overhaul, switch off
- N15: A blank site offers to add the equipment; units outside every period are named
- N21: A unit with an upfront cost and no lifetime: the assumed years and its last year are named, and the real lifetime is asked for
