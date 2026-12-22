# Normal navigation logs HTTP 409/404 in the console

Status: needs-triage (still so on 2026-12-22 for study-chain/assumptions; power-quality adds a 409 network_busy)
Severity: polish
Area: dc (walkthrough e2e-2026-12-09), step: Whole app

## What happened

Opening Profiles, Study chain and Assets logs 409 on /time-base-fidelity and /study-chain/assumptions and 404 on /intent-comparison. The first two are deliberate structured refusals ('project does not use linked representative days'); the UI shows nothing wrong. Noise for anyone debugging.

## Suggested fix

Return 200 with a 'not applicable' body, or leave: owner's call.

Shots: (console)
