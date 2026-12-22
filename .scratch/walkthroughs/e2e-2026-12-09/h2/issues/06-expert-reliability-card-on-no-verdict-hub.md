# H2 hub walk 06: expert reliability card on no verdict hub

Status: needs-triage
Recheck 2026-12-22 (f11b1555): unchanged: "0 MWh unserved of 348.93 MWh allowed".
Severity: major
Area: h2 (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Expert Results Summary says 'Reliability: 0 MWh unserved of 348.93 MWh allowed' and 'Reliability target 0 MWh of 348.93 MWh', while Guided says there is no reliability verdict for this site type.

## Why it matters

Reads as a pass for a check the site type does not have. Electricity unserved energy is not hydrogen delivery.

## Suggested fix

For no-verdict templates show 'not applicable' with the hydrogen-delivery check instead. Results readers are in #2409's files.
