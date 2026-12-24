# After the investment case ran, the button still reads 'Run the investment case' in the primary red

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there)
Severity: polish
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Step 10: once NPV and IRR show, the same red primary button remains and says 'Run the investment case' (shot 03). Nothing says whether the numbers are current.

## Why it matters

A primary-coloured button suggests the work is not done; 'Run again' with a stale note would be clearer.

## Suggested fix

In `hubDesign/cards/ResultsHeadline*` / `PlantResult*` (GR 11, PG 14 own these). Filed.
