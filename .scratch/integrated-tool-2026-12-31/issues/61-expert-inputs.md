# Expert: inputs

Status: ready-for-agent
Blocked by: 60, 47

Package C5 of `../plan.md`, step 5 of its order. Builder track: **Expert**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

Build order (files, slices, tests): `../orders/61-expert-inputs.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Years, demand, time series, prices, failures; the same fields and editor as Guided.

## Done when

Each value has one place and shows the same in both modes.

## Takes in

PARAM-REVIEW-1

## Functions (84, `../../one-template-2026-12-30/functions.tsv`)

- A12: Add a load (demand)
- A16: Manage energy carriers
- A20: Edit load properties
- A28: Attach time profile/price series from the asset card
- A71: Import tariff or PPA contract terms from PDF or live lookup
- B01: See the current time axis and its summary
- B02: Choose single year or multi-year (investment periods) mode
- B03: Add or remove investment years
- B04: Set study window and time step length
- B05: Set the time window per investment year (weather year per period)
- B06: Cut the year to random sample weeks per month
- B07: Edit snapshot weights
- B08: Enter load growth stages for a generic site (no horizon screen)
- B09: Template time base: one week, chronological year or window
- B10: Weight each investment year in the objective
- B11: Auto-discount the investment years
- B12: Scale load per carrier per year, or grow it %/yr
- B16: Browse time series per component, single or summed view
- B17: Download an Excel fill-in template for series
- B18: Upload load series file (many columns)
- B19: Upload generator or link series file
- B20: Upload one CSV series for any component and field
- B21: Edit series values by hand in a grid
- B22: Delete an uploaded or inherited series
- B23: Make simple exemplary profile (daily load, solar, constant)
- B24: Generate a load profile from an archetype
- B25: Upload a measured meter file for one load
- B27: Set maintenance windows as availability (generator or link)
- B30: Build a time-of-use price for generator or link
- B31: Build water inflow for hydro storage
- B33: Upload a measured series for an availability or price field
- B34: Take the current series back for refining
- B35: Refine a pending series
- B36: Reshape a renewable profile to a calibration target
- B37: List pending profiles and queued jobs; compare with current
- B38: Apply one or several pending profiles to the model
- B39: Generate default profiles for everything, after review
- B40: Confirm the source of series with no record
- B42: Check which wind/solar plants are ready; set bus coordinates
- B43: Generate wind/solar profile for one plant or all ready ones
- B44: Tune a plant profile with turbine or panel settings
- B45: Profile Studio: generate profiles for typed points
- B46: Check whether representative days judge the year fairly
- B47: Analyse a fast power trace and mark storage for smoothing
- C08: Data-centre load definition at creation
- D16: Track where asset health data came from (ledger)
- D24: Define normal and emergency events for dispatch
- D38: Allow demand response (shift or shed load)
- D46: Enter outage data for an asset
- D47: Use assumed outage ranges (good and bad case)
- D48: Define common causes (one event takes out several assets)
- D49: Plan maintenance windows
- D50: Define stress cases (heat, dark calm, profiles)
- D62: Mark a site load as critical from outage results
- D65: Add your own risk rows and export the table as CSV
- E02: Set connection agreement (firm, non-firm, flexible capacity)
- E03: Define a group connection shared by several members
- E04: Build the import tariff (energy, demand, fixed charges)
- E05: Preview the bill a draft tariff would give
- E06: Fill tariff values from an uploaded PDF
- E07: Import a US utility tariff from a URDB file
- E08: Choose export and wholesale import price series
- E09: Upload or create a price or other time series
- E10: Upload metered load history (peaks and energy)
- E11: Fetch day-ahead market prices from ENTSO-E
- E12: Load CAISO nodal prices from a downloaded file
- E13: Set demand charge items, starting peak and power factor
- E14: Add a power purchase agreement (PPA)
- E15: Add a contract for difference (CfD)
- E16: Add a demand response contract
- E17: Add an asset lease or energy-as-a-service contract
- E18: Add a retail supply contract
- E19: Fill PPA values from an uploaded PDF
- E20: See off-site PPAs and open them
- E22: Choose how the site earns (business case revenue preset)
- E23: Apply a market pack (reserve and market products by zone)
- E24: Define reserve products and their capacity prices
- E32: Set grid carbon-free share and reference purchases
- E40: Ask the case to solve for the PPA price
- E41: Set expected grid outage hours for island backup value
- E64: See the estimated price effect of extending the grid connection
- H70: Set what a Library series means
- N07: Growth of each need between two years (same, even, percent, own values)
- N08: Technology cost falling over the years, per kind of equipment
