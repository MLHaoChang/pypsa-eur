# Guided steps 1 to 3: place, years, site today

Status: ready-for-agent
Blocked by: 20, 25, 34

Package C2 of `../plan.md`, step 4 of its order. Builder track: **Guided steps 1 to 8**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/45-guided-steps-1-to-3-place-years-site-today.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

"What is on your site?" with the four views, build it yourself, units already there.

## Done when

A site can be built from nothing without leaving Guided.

## Takes in

SITE-BUILD-1, EXISTING-SITE-1

## Functions (33, `../../one-template-2026-12-30/functions.tsv`)

- A01: Add a bus (node)
- A02: Add a line between two buses
- A03: Add a transformer between two voltage levels
- A13: Add any other model attribute at creation
- A15: Add shunt impedance
- A22: Edit line properties
- A23: Edit transformer properties
- A24: Edit a bus: name, voltage, position, energy-hub tags
- A34: Delete an asset, or a bus with everything on it
- A53: Draw a site boundary and group buses into a site
- A54: Confirm the site location (coordinates)
- A69: Fill asset values from a CSV/Excel equipment list
- A70: Fill asset values from a PDF datasheet
- A76: Set X/R ratio of the grid connection point
- B01: See the current time axis and its summary
- B02: Choose single year or multi-year (investment periods) mode
- B03: Add or remove investment years
- B04: Set study window and time step length
- B05: Set the time window per investment year (weather year per period)
- B06: Cut the year to random sample weeks per month
- B07: Edit snapshot weights
- B09: Template time base: one week, chronological year or window
- B10: Weight each investment year in the objective
- B11: Auto-discount the investment years
- B41: Choose the project weather source and year
- B46: Check whether representative days judge the year fairly
- C56: Set existing capacity, retirement by age (no replace/upgrade function)
- E01: Set the site grid connection point (import and export link)
- F04: Set site type and point-of-connection data
- F05: Choose the grid code for the project
- H59: Read a network diagram picture into a model
- N06: Existing unit: year built, condition, end of life; replace, convert, overhaul, switch off
- N15: A blank site offers to add the equipment; units outside every period are named

## From the review of all templates (31 December 2026)

- [ ] The first question of the microgrid and "What is on site today?" (task 25 brings the data).
- [ ] A US place sets currency, frequency, voltages, tax pack and tariffs as one confirmed list (task 92, PR 3).
- [ ] The connection offer in view, not under "More": agreed power, firm or not, the year it can grow.

Size: no change of size.
