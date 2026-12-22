# Control strategy cannot be proposed on the stock data-centre template

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

After a successful campus run, Grid-forming says 'the grid-strength study gave no fault level at bus IT_BUS, so their control cannot be proposed', with no next step. `strength.rows`: IT_BUS `sk_intact_mva` 135.7, `sk_worst_mva` null, because losing the single site transformer cuts the bus off.

## Cause and suggested fix

Radial buses have no worst-case level by construction. Decide (GK A): use the intact level with a note, or name the way out (a second transformer). needs-triage.
