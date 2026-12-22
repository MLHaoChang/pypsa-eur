# LCOE card says 'Checked figures are off on this installation; an administrator can turn them on'

Status: needs-triage (still so on 2026-12-22, f11b1555)
Severity: minor
Area: dc (walkthrough e2e-2026-12-09), step: Results → LCOE card

## What happened

Guided and Expert both show 'LCOE (real): Not available for this run' with this sentence. 'Checked figures' is not a term the user has met, and a single user on their own machine has no administrator.

## Suggested fix

Name the actual switch in plain words, or point straight to the Investment case's LCOE as the second sentence already does. Files: results/ and ResultsHeadline* (held by #2409/#2413).

Shots: shots/12-after-run.small.png
