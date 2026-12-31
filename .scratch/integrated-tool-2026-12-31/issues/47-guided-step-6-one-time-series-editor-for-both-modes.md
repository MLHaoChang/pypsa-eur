# Guided step 6: one time series editor for both modes

Status: ready-for-agent
Blocked by: 14, 08

Package C2 of `../plan.md`, step 4 of its order. Builder track: **Guided steps 1 to 8**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check, Security (file upload).

Build order (files, slices, tests): `../orders/47-guided-step-6-one-time-series-editor-for-both-modes.md`; rules for all pages: `../page-orders.md`; tests the pages replace: `../tests-replaced.md`.

## What

Flat, hourly, daily, weekly or uploaded, for load, sun, wind, prices, outages, maintenance; opened from every view and back. VISUAL-INPUT-1 (owner, 31 December): inputs with many values are shown as a picture that changes at once, never a single value; which ones, and the rules, stand in `.scratch/one-template-2026-12-30/review-2026-12-31/checklist.md`, last section. Here: the curve is the page, blocks and points can be dragged.

## Done when

A series entered once shows the same in Guided, Expert, card and engine.

## Takes in

TIME-SERIES-1, STEP-AVERAGE-1

## Functions (26, `../../one-template-2026-12-30/functions.tsv`)

- A28: Attach time profile/price series from the asset card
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
- B47: Analyse a fast power trace and mark storage for smoothing
- E10: Upload metered load history (peaks and energy)

## From the review of all templates (31 December 2026)

- [ ] Arrivals and calls as a way to make a series: list, log or window, with the peak inside the hour beside the hourly value (task 87).
- [ ] The page says which hours are calculated and lets the user change them (task 85).

Size: no change of size.
