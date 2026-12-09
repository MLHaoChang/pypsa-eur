# After a finance-input edit, Guided Results says 'Out of date. Run again' and the only button offered does not clear it

Status: needs-triage (held for PG 14; not fixed in #2483: needs a backend diagnosis of why an investment-case run leaves the tiles stale, beyond WALK-FIX-1 size)
Severity: major
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

IPP, solved and with its investment case. Expert > Economics: change the PPA target and 'Save the finance inputs'. Guided step 10 now shows 'Out of date: The inputs changed after the last run. Run again to see the figures.' on Net revenue per year, Project NPV and Project IRR. The only button is 'Run the investment case'; pressing it (POST /api/results/investment_case 200, twice) leaves all three tiles out of date. Only the optimisation (step 9, 15 s) clears them, after which the NPV and IRR read 'Not run yet' and the investment case must be run again: three runs for one edit, and the card names none of them.
Net revenue 'From the optimisation' is also flagged although the finance inputs cannot change a dispatch (I did not confirm whether the WACC feeds the LP discount rate here).

## Why it matters

A dead end: the button the card offers does not do what the card says. A user who only changed a PPA target loses the dispatch figure too.

## Suggested fix

Say which run is stale ('Run the optimisation again') and put that button on the card; flag only the tiles that depend on the changed input. Belongs to the provenance work (PG 14, #2409): `ResultsOutOfDate.tsx` / `ResultsHeadline.tsx`, not touched here.

Shots: shots/09-ipp-out-of-date-after-finance-edit.small.png
