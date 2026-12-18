# Opening Grid study logs a 404 (intent-comparison); Grid study results logs a 409 (gridspine status)

Status: needs-triage
Severity: polish
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

GET /api/projects/<p>/intent-comparison returns 404 on every open of Expert > Grid study before any comparison is run. GET /api/gridspine/<p>/status returns 409 on Grid study results. Neither shows to the user; both are errors in a log and in a browser console.

## Why it matters

'Nothing yet' should be a 200 with an empty body. Real errors are harder to see among them.

## Suggested fix

Return an empty result for 'none yet' and render the same card.
