# Process walk 06: IPP Assets summary says '3 sized by the study' while wind and PV read 'fixed at 60 MW' and 'fixed at 41.67 MW'

Status: ready-for-agent
Severity: minor
Area: process (WALK-E2E-1, WALK-FIX-1: fix)

## What was seen

Guided section 5 for the IPP: '3 assets · 3 sized by the study', 'No chart: no asset has a fixed size.', 'Sized by the study, not drawn: wind_farm, pv_plant, bess', and two lines below, 'wind_farm ... Capacity: fixed at 60 MW', 'pv_plant ... Capacity: fixed at 41.67 MW'. The wind and PV plants are extendable (so their build cost is counted) with minimum equal to maximum. Shot 32.

## Why it matters

The summary contradicts the rows under it; a developer reads that the study may change the plant sizes.

## Suggested fix

In `holdSummary.ts` and the chart filter, treat an extendable asset whose minimum and maximum size are equal as fixed (the row text already does). Small, frontend only, with a unit test. I will fix this.

Files: pages/hubDesign/holdSummary.ts:47-97, holdWords.ts:48
