# Process walk 09: Ammonia results say 'From the reliability study' and 'Sizes the reliability study chose' for an optimisation

Status: needs-triage
Severity: minor
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Guided Results for the Green Ammonia Hub: 'No reliability verdict for this site type', then 'From the reliability study, 2026-12-09 00:55' above the cost cards, and under Sized design 'Sizes the reliability study chose for the assets marked sized by the study'. Same finding as H2 walkthrough 03. 'Simulation runs per reliability check: 500 runs' also sits in WHAT WE ASSUMED. Shot 10.

## Why it matters

Reads as if a reliability study ran.

## Suggested fix

Say 'From the optimisation' when there is no verdict, and drop the reliability line from the assumptions for no-verdict templates. Results readers (#2409), so filed; see H2 03.

Files: pages/hubDesign/cards/ResultsCard.tsx, pages/results/SizedDesignTable.tsx:143
