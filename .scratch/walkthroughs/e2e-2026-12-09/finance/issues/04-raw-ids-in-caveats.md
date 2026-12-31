# Caveats show raw ids and an unrounded number

Status: done (#2450; rechecked 2026-12-22 on f11b1555: seen in the app)
Severity: minor
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

'Export on bill:injection degrades ...', 'Export on export_price:export_price degrades ...', and 'bess charges from 47832.74 MWh of surplus generation'. Raw ids and a number with 2 decimals and no separator (RAW-NAMES-1).

## Why it matters

The words should be the user's words; 47832.74 MWh is false precision.

## Suggested fix

Word the target ('the injection bill item', 'the export price') and round the energy with a thousands separator in `financeModel.ts`. Fix small, this walk.
