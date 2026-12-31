# Growth and the hardest year of each stage

Status: ready-for-agent
Blocked by: 25, 30

Package B2 of `../plan.md`, step 4 of its order. Builder track: **Years and energy**. Led by: planning lead. Reviewed by: GK A2 (engine), SP18 (second pass).

## What

Growth per year, constant, falling, by rate, jumps or a list; judged years in every engine; falling cost of technology. Prices, upkeep, efficiency and energy prices follow the projection chosen in the library for the year a unit is built or a year is judged (LIBRARY-YEARS-1). Steps are a kind of growth of their own, chosen per interval and per load (GROWTH-STEP-1). Example that must hold: 100 MW from 2027 to the end of 2029, 150 MW from 2030.

## Done when

A goal met in the first year but missed later in the stage is no longer "reached".

## Takes in

GROWTH-PATH-1, issue 15

## Functions (15, `../../one-template-2026-12-30/functions.tsv`)

- B01: See the current time axis and its summary
- B02: Choose single year or multi-year (investment periods) mode
- B03: Add or remove investment years
- B04: Set study window and time step length
- B05: Set the time window per investment year (weather year per period)
- B06: Cut the year to random sample weeks per month
- B07: Edit snapshot weights
- B08: Enter load growth stages for a generic site (no horizon screen)
- B10: Weight each investment year in the objective
- B11: Auto-discount the investment years
- B12: Scale load per carrier per year, or grow it %/yr
- C54: Set min/max capacity per investment year (vintage bounds)
- F08: Set connection capacity (MW) by investment period
- N07: Growth of each need between two years (same, even, percent, own values)
- N08: Technology cost falling over the years, per kind of equipment
