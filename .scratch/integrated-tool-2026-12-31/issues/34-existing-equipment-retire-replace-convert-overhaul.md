# Existing equipment: retire, replace, convert, overhaul

Status: ready-for-agent
Blocked by: 25

Package B3 of `../plan.md`, step 4 of its order. Builder track: **Existing equipment**. Led by: planning lead. Reviewed by: GK A2 (engine), SP18 (second pass), Finance.

## What

Site today with its grid connection data and the year it can be enlarged. Builds on #3374, #3383, #3455.

## Done when

A diesel that retires inside a stage is missing from that year in every engine.

## Takes in

LEGACY-1

## Functions (9, `../../one-template-2026-12-30/functions.tsv`)

- A18: Edit a generator's properties
- A19: Edit storage (unit or store) properties
- A21: Edit link/converter properties
- C56: Set existing capacity, retirement by age (no replace/upgrade function)
- E28: Set the default asset lifetime
- E34: Set commissioning dates, capex phasing, contingency and replacements
- E35: Set price escalation and asset degradation
- N06: Existing unit: year built, condition, end of life; replace, convert, overhaul, switch off
- N21: A unit with an upfront cost and no lifetime: the assumed years and its last year are named, and the real lifetime is asked for

## From the review of all templates (31 December 2026)

- [ ] Overhaul and stack change use one way: a cost and a stop in the year. The electrolyser's running hours that trigger it are task 90.

Size: no change of size.
